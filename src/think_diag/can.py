"""CAN bus trace parsing and decoding for Think City EV."""

import re
from pathlib import Path
from typing import NamedTuple

import cantools
from serial.tools import list_ports

# CANable device constants
CANABLE_USB_VID_PID = "1a86:7523"
CANABLE_USB_VID = 0x1A86
CANABLE_USB_PID = 0x7523
CAN_BITRATE = 500_000


class TrcMessage(NamedTuple):
    """A parsed PCAN-View .trc trace line."""

    msg_num: int
    time_ms: float
    direction: str
    can_id: int
    dlc: int
    data: bytes


def find_dbc(dbc_path: str | None = None) -> Path:
    """Find the ThinkCAN.dbc file.

    Searches: explicit path > doc/ThinkCAN.dbc relative to project root.
    """
    if dbc_path:
        p = Path(dbc_path)
        if p.exists():
            return p
        raise FileNotFoundError(f"DBC file not found: {dbc_path}")

    # Walk up from this file to find the project root (where doc/ lives)
    current = Path(__file__).resolve().parent
    for _ in range(5):
        candidate = current / "doc" / "ThinkCAN.dbc"
        if candidate.exists():
            return candidate
        current = current.parent

    raise FileNotFoundError(
        "Cannot find ThinkCAN.dbc. Use --dbc to specify the path."
    )


def load_dbc(dbc_path: str | None = None) -> cantools.database.Database:
    """Load and return the DBC database."""
    path = find_dbc(dbc_path)
    return cantools.database.load_file(str(path), strict=False)


def parse_trc_line(line: str) -> TrcMessage | None:
    """Parse a single PCAN-View .trc v1.1 line.

    Returns a TrcMessage or None if the line is not a data line.
    """
    line = line.strip()
    if not line or line.startswith(";"):
        return None

    m = re.match(
        r"\s*(\d+)\)\s+([\d.]+)\s+(Rx|Tx)\s+([0-9A-Fa-f]+)\s+(\d+)\s+((?:[0-9A-Fa-f]{2}\s*)*)",
        line,
    )
    if not m:
        return None

    return TrcMessage(
        msg_num=int(m.group(1)),
        time_ms=float(m.group(2)),
        direction=m.group(3),
        can_id=int(m.group(4), 16),
        dlc=int(m.group(5)),
        data=bytes(int(b, 16) for b in m.group(6).strip().split()),
    )


def parse_trc_file(path: str | Path) -> list[TrcMessage]:
    """Parse all data lines from a .trc file."""
    messages = []
    with open(path) as f:
        for line in f:
            msg = parse_trc_line(line)
            if msg is not None:
                messages.append(msg)
    return messages


def decode_message(
    db: cantools.database.Database, can_id: int, data: bytes
) -> tuple[str, dict[str, object]] | None:
    """Decode a CAN message. Returns (message_name, signals_dict) or None."""
    try:
        msg = db.get_message_by_frame_id(can_id)
    except KeyError:
        return None

    try:
        decoded = msg.decode(data, decode_choices=True, scaling=True)
    except Exception:
        return None

    return (msg.name, decoded)


def find_fault_signals(
    db: cantools.database.Database,
) -> dict[int, list[str]]:
    """Identify all fault/error signals in the DBC, grouped by frame ID.

    Returns a dict mapping frame_id -> list of signal names that represent
    fault conditions. Focuses on signals whose names contain known fault
    keywords, within messages that carry error/fault/diagnostic data.
    """
    _FAULT_MSG_PATTERNS = re.compile(
        r"(Present_SC_Errors|Present_OC_Errors|CHG_Errors|CDCM_Error"
        r"|Diagnostic_Faults|_Fault|_Error)",
        re.IGNORECASE,
    )
    _FAULT_SIG_PATTERNS = re.compile(
        r"(Error|Fault|Failed|Active_Flt_|Latched_Flt_|History_Flt_"
        r"|sys_.*[Ee]rror|sys_.*[Tt]emp[Ee]rror|Too_Many_Failed"
        r"|sys_highestErrCat|sys_isoerror|sys_errGeneral)",
    )
    # Signals in general status messages that indicate a fault
    _STATUS_FAULT_SIGS = {
        "PCUFault", "PCU_Fault", "EBDFailed", "ABSFailed",
        "ABSStatus", "EBDStatus", "ESPStatus", "ESPSystemStatus",
    }

    fault_map: dict[int, list[str]] = {}
    for msg in db.messages:
        sigs: list[str] = []
        # If the message name matches a fault pattern, include all its signals
        if _FAULT_MSG_PATTERNS.search(msg.name):
            sigs = [s.name for s in msg.signals]
        else:
            # Otherwise, pick individual signals that look fault-related
            for sig in msg.signals:
                if (
                    _FAULT_SIG_PATTERNS.search(sig.name)
                    or sig.name in _STATUS_FAULT_SIGS
                ):
                    sigs.append(sig.name)
        if sigs:
            fault_map[msg.frame_id] = sigs
    return fault_map


def is_signal_faulted(sig_name: str, value: object) -> bool:
    """Determine if a decoded signal value indicates an active fault.

    Boolean fault signals: 1 = fault present.
    Multi-value status signals: non-zero generally means a fault state.
    String values from decode_choices: check for known fault keywords.
    """
    if isinstance(value, str):
        v = value.lower()
        return any(kw in v for kw in ("error", "fault", "failed", "shutdown"))
    if isinstance(value, (int, float)):
        return value != 0
    return False


def find_warning_signals(
    db: cantools.database.Database,
) -> dict[int, list[str]]:
    """Identify signals whose DBC value definitions indicate warning states.

    Scans every signal for choice labels containing warning/error keywords
    (e.g. "General error active", "overtemp", "Fault present").  Returns a
    dict mapping frame_id -> list of signal names that can carry a warning.
    """
    _WARNING_VAL = re.compile(
        r"(error|fault|failed|shutdown|overtemp|overcurrent|overvoltage"
        r"|warning|missing|deflation|interrupt|delayed|waiting"
        r"|shorted|open line|limphome|low)",
        re.IGNORECASE,
    )
    # Labels that *look* like a keyword match but actually mean "all clear".
    _BENIGN_VAL = re.compile(
        r"^(no error|no problem|no delay|fault not present"
        r"|less than 10% failed cells|do not interrupt charging"
        r"|no delay in (?:dis)?charge)$",
        re.IGNORECASE,
    )

    warning_map: dict[int, list[str]] = {}
    for msg in db.messages:
        sigs: list[str] = []
        for sig in msg.signals:
            if not sig.choices:
                continue
            for _val, label in sig.choices.items():
                label_str = str(label).strip()
                if _WARNING_VAL.search(label_str) and not _BENIGN_VAL.match(
                    label_str
                ):
                    sigs.append(sig.name)
                    break
        if sigs:
            warning_map[msg.frame_id] = sigs
    return warning_map


def is_warning_active(value: object) -> bool:
    """Return True when a decoded signal value represents a non-normal state."""
    if isinstance(value, str):
        return value.lower() not in (
            "off",
            "light off",
            "none",
            "ok",
            "normal",
            "0",
            "no error",
            "no problem",
            "no delay in charge",
            "no delay in discharge",
            "fault not present",
            "do not interrupt charging",
            "less than 10% failed cells",
            "park",
            "unknown state",
        )
    if isinstance(value, (int, float)):
        return value != 0
    return False


def parse_filter_ids(filter_str: str) -> set[int]:
    """Parse a comma-separated list of CAN IDs (decimal or 0x hex)."""
    ids = set()
    for id_str in filter_str.split(","):
        ids.add(int(id_str.strip(), 0))
    return ids


# --- USB/CAN interface detection ---


def list_serial_devices() -> list[dict[str, str]]:
    """Return all USB serial ports found on the system.

    Unlike find_canable_devices(), this applies no VID/PID filter.
    Returns a list of dicts with keys: port, vid, pid, manufacturer, product.
    """
    devices = []
    for port_info in sorted(list_ports.comports(), key=lambda p: p.device):
        if port_info.vid is None:
            continue  # skip non-USB ports (e.g. Bluetooth pseudo-ttys)
        devices.append({
            "port": port_info.device,
            "vid": f"{port_info.vid:04x}",
            "pid": f"{port_info.pid:04x}",
            "manufacturer": port_info.manufacturer or "Unknown",
            "product": port_info.description or "Unknown",
        })
    return devices


def find_canable_devices() -> list[dict[str, str]]:
    """Detect CANable (CH340) devices on USB serial ports.

    Uses pyserial's cross-platform port enumeration (works on Linux and macOS).
    Returns a list of dicts with keys: port, vid, pid, manufacturer, product.
    """
    devices = []
    for port_info in sorted(list_ports.comports(), key=lambda p: p.device):
        if port_info.vid != CANABLE_USB_VID or port_info.pid != CANABLE_USB_PID:
            continue
        devices.append({
            "port": port_info.device,
            "vid": f"{port_info.vid:04x}",
            "pid": f"{port_info.pid:04x}",
            "manufacturer": port_info.manufacturer or "Unknown",
            "product": port_info.description or "Unknown",
        })

    return devices


def create_can_bus(port: str = "/dev/ttyUSB0", tty_baudrate: int = 2_000_000) -> "can.BusABC":
    """Create a python-can Bus connected to a SLCAN adapter.

    tty_baudrate controls the serial link speed. Most SLCAN adapters run at
    115,200 baud; generic CH340/SJA1000 analyzers typically use 2,000,000 baud.
    """
    import can

    return can.Bus(
        interface="slcan",
        channel=port,
        bitrate=CAN_BITRATE,
        ttyBaudrate=tty_baudrate,
    )


# ---------------------------------------------------------------------------
# Binary serial protocol  (AA [0xC0|DLC] ID_LE[2] DATA[DLC] 55)
# Used by many Chinese USB-CAN analyzers (CH340-based, 2 Mbaud).
# ---------------------------------------------------------------------------

class BinaryCANFrame:
    """A CAN frame decoded from the AA…55 binary serial protocol."""

    __slots__ = ("arbitration_id", "data", "is_extended_id")

    def __init__(self, arbitration_id: int, data: bytes, is_extended_id: bool = False):
        self.arbitration_id = arbitration_id
        self.data = data
        self.is_extended_id = is_extended_id


class BinarySerialBus:
    """CAN bus reader for the AA [0xC0|DLC] ID_LE[2] DATA[DLC] 55 binary protocol.

    The device streams frames autonomously at power-on — no init commands required.
    """

    _START = 0xAA
    _END = 0x55

    def __init__(self, port: str, tty_baudrate: int = 2_000_000):
        import serial as _serial
        self._ser = _serial.Serial(port, baudrate=tty_baudrate, timeout=0.5)
        self._buf = bytearray()

    def recv(self, timeout: float = 2.0) -> BinaryCANFrame | None:
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = self._ser.read(512)
            if chunk:
                self._buf += chunk
            frame = self._parse_next()
            if frame is not None:
                return frame
        return None

    def _parse_next(self) -> BinaryCANFrame | None:
        buf = self._buf
        while len(buf) >= 5:  # minimum frame: AA INFO ID_L ID_H 55 (DLC=0)
            idx = buf.find(self._START)
            if idx == -1:
                buf.clear()
                return None
            if idx:
                del buf[:idx]
            if len(buf) < 2:
                return None
            dlc = buf[1] & 0x0F
            frame_len = 5 + dlc
            if len(buf) < frame_len:
                return None
            if buf[frame_len - 1] != self._END:
                del buf[0]  # resync past this AA byte
                continue
            can_id = buf[2] | (buf[3] << 8)
            data = bytes(buf[4:4 + dlc])
            del buf[:frame_len]
            return BinaryCANFrame(can_id, data)
        return None

    def __iter__(self):
        while True:
            frame = self.recv(timeout=2.0)
            if frame is not None:
                yield frame

    def send(self, arbitration_id: int, data: bytes) -> None:
        """Send a CAN frame using the binary serial protocol."""
        dlc = len(data)
        frame = bytearray()
        frame.append(self._START)
        frame.append(0xC0 | dlc)
        frame.append(arbitration_id & 0xFF)
        frame.append((arbitration_id >> 8) & 0xFF)
        frame.extend(data)
        frame.append(self._END)
        self._ser.write(bytes(frame))

    def shutdown(self) -> None:
        self._ser.close()


# ---------------------------------------------------------------------------
# BMS reset command  (0x61E / 0x61F)
# ---------------------------------------------------------------------------

# Clear service fault codes: send to 0x61E
BMS_RESET_ID = 0x61E
BMS_RESET_DATA = bytes([0x04, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])

# Expected acknowledgement from BMS on 0x61F
BMS_RESET_ACK_ID = 0x61F
BMS_RESET_ACK_DATA = bytes([0x04, 0x11, 0xAA, 0x00, 0x00, 0x00, 0x00, 0x00])


def send_can_frame(bus: "BinarySerialBus | can.BusABC", arbitration_id: int, data: bytes) -> None:
    """Send a CAN frame on the bus, handling both bus types."""
    if isinstance(bus, BinarySerialBus):
        bus.send(arbitration_id, data)
    else:
        import can
        msg = can.Message(arbitration_id=arbitration_id, data=data, is_extended_id=False)
        bus.send(msg)


def detect_bus_protocol(port: str, tty_baudrate: int) -> str:
    """Sniff the serial port and return 'binary' or 'slcan'.

    Opens the port at the given baud rate, reads up to 128 bytes for 1 second,
    and looks for the AA…55 binary frame pattern.
    """
    import serial as _serial
    try:
        ser = _serial.Serial(port, baudrate=tty_baudrate, timeout=1.0)
    except _serial.SerialException:
        return "slcan"
    with ser:
        sample = ser.read(128)
    if len(sample) < 4:
        return "slcan"
    # Binary protocol: 0xAA start + 0x55 end bytes appear in multiples
    if sample.count(0xAA) >= 2 and 0x55 in sample:
        return "binary"
    return "slcan"


def open_bus(port: str, tty_baudrate: int = 2_000_000, protocol: str = "auto") -> "BinarySerialBus | can.BusABC":
    """Open the appropriate bus object based on detected or specified protocol."""
    if protocol == "auto":
        protocol = detect_bus_protocol(port, tty_baudrate)
    if protocol == "binary":
        return BinarySerialBus(port, tty_baudrate)
    return create_can_bus(port, tty_baudrate)
