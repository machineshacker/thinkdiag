"""Simulated Think City CAN bus for testing the tool without a car.

The CDCM is the original firmware (cdcm/cdcm.hex) running in the PIC18 emulator
from cdcm/analysis/tools.  A 0x776 request is copied into the firmware's RX
mailbox and processed by its own ``vcan_rx_process`` and ``diag_handler``, so the
0x77E reply and the EEPROM latch write come from the real code.  The periodic
0x408/0x409/0x045 frames are built from the firmware's latch flag.

The BMS is a model: while the CDCM requests Terminate Fuel it latches the codes
seen on the faulted car (cdcm/notes.md): contactor code 43 "PTC Heater Fault",
highest error reason 5 and Remote_Comm_Fault.  It answers the 0x61E reset with
the 0x61F ack.
"""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from functools import lru_cache
from pathlib import Path

import can

from think_diag.bms_codes import EDL_DATA00_ID
from think_diag.can import BMS_RESET_ACK_DATA, BMS_RESET_ACK_ID, BMS_RESET_DATA, BMS_RESET_ID
from think_diag.cdcm import (
    BMS_PTC_CONTACTOR_CODE,
    CDCM_DIAG_REQ_ID,
    CDCM_DIAG_RESP_ID,
    CDCM_ERROR_ID,
    CDCM_PTC_ID,
    FUEL_CUTOFF_TERMINATE,
)

# Firmware addresses (cdcm/analysis/symbols.txt).
EE_WRITE = 0x0402          # W = data, [0x020] = address
VCAN_RX_PROCESS = 0x24C2   # sets vflags.DIAG_REQ from the 0x776 mailbox
DIAG_HANDLER = 0x26E6
BSR = 0xFE0
VFLAGS = 0x074
DIAG_RESP_PENDING = 0x20   # vflags bit 5
DIAG_RESP = 0x075          # 0x77E payload 0x075..0x07C
FLAGS_09A = 0x09A
HV_MISSING_LATCH = 0x01    # flags_09A bit 0, mirrors EEPROM[0x0A]
RX776_NEW = 0x163
RX776_D0 = 0x164
EEPROM_BASE = 0xF00000
EE_LATCH_ADDR = 0x0A

CDCM_STATUS_ID = 0x408
FUEL_CUTOFF_NORMAL = 2
BMS_ERR_REASON_SEEN = 5    # "Current Limit On High Temperature", per cdcm/notes.md
SIM_TICK_S = 0.1           # 0x045 / 0x610 period; 0x408 / 0x409 every 5 ticks


def find_cdcm_dir() -> Path:
    """Find the cdcm/ reverse-engineering folder (firmware image + emulator)."""
    current = Path(__file__).resolve().parent
    for _ in range(5):
        candidate = current / "cdcm"
        if (candidate / "cdcm.hex").exists() and (
            candidate / "analysis" / "tools" / "pic18emu.py"
        ).exists():
            return candidate
        current = current.parent
    raise FileNotFoundError("Cannot find cdcm/cdcm.hex and cdcm/analysis/tools/pic18emu.py.")


@lru_cache(maxsize=None)
def _load_firmware(cdcm_dir: Path):
    """Import the emulator and parse the firmware image once."""
    tools = str(cdcm_dir / "analysis" / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import pic18emu

    return pic18emu.Emu, pic18emu.load_hex(str(cdcm_dir / "cdcm.hex"))


class SimulatedCdcm:
    """The CDCM firmware's diagnostic path, emulated."""

    def __init__(self, latched: bool | None = None, cdcm_dir: Path | None = None):
        emu_cls, mem = _load_firmware(cdcm_dir or find_cdcm_dir())
        self.eeprom = bytearray(mem.get(EEPROM_BASE + a, 0xFF) for a in range(256))
        if latched is not None:
            self.eeprom[EE_LATCH_ADDR] = int(latched)
        self._emu = emu_cls(mem)
        self._emu.hooks[EE_WRITE] = self._ee_write
        # Power-up: the firmware copies EEPROM[0x0A] into the RAM flag.
        if self.eeprom[EE_LATCH_ADDR] == 1:
            self._emu.ram[FLAGS_09A] |= HV_MISSING_LATCH

    def _ee_write(self, emu) -> None:
        self.eeprom[emu.ram[0x020]] = emu.w
        emu.pc = emu.stack.pop()

    @property
    def latched(self) -> bool:
        return bool(self._emu.ram[FLAGS_09A] & HV_MISSING_LATCH)

    def latch_hv_missing(self) -> None:
        """Latch the fault as ptc_control does when the heater reports HV missing."""
        self.eeprom[EE_LATCH_ADDR] = 1
        self._emu.ram[FLAGS_09A] |= HV_MISSING_LATCH

    def receive(self, frame_id: int, data: bytes) -> list[tuple[int, bytes]]:
        """Feed a vehicle-CAN frame to the firmware; return any frames it sends back."""
        if frame_id != CDCM_DIAG_REQ_ID:
            return []
        ram = self._emu.ram
        ram[RX776_D0:RX776_D0 + 8] = bytes(data).ljust(8, b"\x00")[:8]
        ram[RX776_NEW] |= 1
        # Same bank selects as the firmware's main loop.
        ram[BSR] = 1
        self._emu.call(VCAN_RX_PROCESS)
        ram[BSR] = 0
        self._emu.call(DIAG_HANDLER)
        if not ram[VFLAGS] & DIAG_RESP_PENDING:
            return []
        ram[VFLAGS] &= ~DIAG_RESP_PENDING & 0xFF
        return [(CDCM_DIAG_RESP_ID, bytes(ram[DIAG_RESP:DIAG_RESP + 8]))]

    def ptc_frame(self) -> tuple[int, bytes]:
        fuel_cut = FUEL_CUTOFF_TERMINATE if self.latched else FUEL_CUTOFF_NORMAL
        return CDCM_PTC_ID, bytes([fuel_cut << 5, 0, 0, 0, 0, 0, 0, 0])

    def status_frames(self) -> list[tuple[int, bytes]]:
        # 0x408: SW 0x0F, HW 0x02, opstate Run.  0x409 byte5 bit4 = PTCHVMissing.
        return [
            (CDCM_STATUS_ID, bytes([0x0F, 0x02, 0x02, 0, 0, 0, 0x7E, 0])),
            (CDCM_ERROR_ID, bytes([0, 0, 0, 0, 0, 0x10 if self.latched else 0, 0, 0])),
        ]


class SimulatedBms:
    """BMS model: latches PTC Heater Fault while the CDCM requests Terminate Fuel."""

    def __init__(self) -> None:
        self.faulted = False

    def update(self, cdcm_terminating: bool) -> None:
        if cdcm_terminating:
            self.faulted = True

    def receive(self, frame_id: int, data: bytes) -> list[tuple[int, bytes]]:
        if frame_id != BMS_RESET_ID or bytes(data) != BMS_RESET_DATA:
            return []
        self.faulted = False
        return [(BMS_RESET_ACK_ID, BMS_RESET_ACK_DATA)]

    def edl_frame(self) -> tuple[int, bytes]:
        # EDL_Data00: byte6 = contactor code, byte7 = err reason << 3 | Remote_Comm_Fault.
        data = bytearray(8)
        if self.faulted:
            data[6] = BMS_PTC_CONTACTOR_CODE
            data[7] = (BMS_ERR_REASON_SEEN << 3) | 1
        return EDL_DATA00_ID, bytes(data)


class SimulatedCarBus:
    """In-process CAN bus with the same recv/send/shutdown surface as the adapters."""

    def __init__(self, cdcm_latched: bool | None = None, cdcm_dir: Path | None = None):
        self.cdcm = SimulatedCdcm(latched=cdcm_latched, cdcm_dir=cdcm_dir)
        self.bms = SimulatedBms()
        self.sent: list[tuple[int, bytes]] = []
        self._queue: deque[can.Message] = deque()
        self._lock = threading.Lock()
        self._tick = 0
        self._next_tick = time.monotonic()

    def _emit(self, frames: list[tuple[int, bytes]]) -> None:
        now = time.time()
        for frame_id, data in frames:
            self._queue.append(
                can.Message(arbitration_id=frame_id, data=data, is_extended_id=False, timestamp=now)
            )

    def _run_ticks(self) -> None:
        now = time.monotonic()
        if now - self._next_tick > 1.0:
            # Nobody read the bus for a while: resync rather than burst.
            self._next_tick = now
        while time.monotonic() >= self._next_tick:
            self._next_tick += SIM_TICK_S
            self.bms.update(self.cdcm.latched)
            frames = [self.cdcm.ptc_frame(), self.bms.edl_frame()]
            if self._tick % 5 == 0:
                frames += self.cdcm.status_frames()
            self._tick += 1
            self._emit(frames)

    def recv(self, timeout: float | None = None) -> can.Message | None:
        deadline = time.monotonic() + (timeout or 0.0)
        while True:
            with self._lock:
                self._run_ticks()
                if self._queue:
                    return self._queue.popleft()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(remaining, 0.01))

    def send(self, msg: can.Message) -> None:
        frame_id, data = msg.arbitration_id, bytes(msg.data)
        with self._lock:
            self.sent.append((frame_id, data))
            self._emit(self.cdcm.receive(frame_id, data) + self.bms.receive(frame_id, data))

    def shutdown(self) -> None:
        pass
