"""ELM327 adapter support (Bluetooth SPP or USB serial).

The ELM327 is driven in CAN monitor mode (``ATMA``) with headers on and CAN
auto-formatting off, so every bus frame arrives as a text line such as::

    301 00 0F A0 12 34 56 78 9A

Classic-Bluetooth (SPP) adapters appear as serial ports once paired —
``/dev/cu.OBDII`` style names on macOS, ``/dev/rfcomm*`` on Linux — so the
same pyserial transport covers both Bluetooth and USB adapters.

An ELM327 link (typically 38400 baud) is far slower than a busy 500 kbit/s
bus.  Use :meth:`Elm327Bus.set_filter` to restrict monitoring to the frame
IDs a view needs; otherwise the adapter reports ``BUFFER FULL`` and frames
are dropped (monitoring restarts automatically).
"""

from __future__ import annotations

import re
import sys
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from serial.tools import list_ports

ELM327_DEFAULT_BAUD = 38_400
# ATSP6 = ISO 15765-4 CAN, 11-bit IDs, 500 kbit/s — the Think City bus.
ELM327_PROTOCOL = "6"

_PROMPT = object()  # sentinel returned by _read_line when '>' is seen

# Name fragments of common ELM327 Bluetooth adapters.
_ELM_NAME = re.compile(
    r"(obd|elm|v-?link|vgate|icar|konnwei|veepeak|carista|scan ?tool)", re.IGNORECASE
)
# macOS built-in serial endpoints that are never OBD adapters.
_NOT_ELM = re.compile(
    r"(bluetooth-incoming-port|debug-console|wlan-debug)", re.IGNORECASE
)


class Elm327Error(Exception):
    """The ELM327 adapter did not respond or rejected a command."""


class Elm327Frame:
    """A CAN frame received through an ELM327 adapter."""

    __slots__ = ("arbitration_id", "data", "is_extended_id")

    def __init__(self, arbitration_id: int, data: bytes, is_extended_id: bool = False):
        self.arbitration_id = arbitration_id
        self.data = data
        self.is_extended_id = is_extended_id


def parse_monitor_line(line: str) -> Elm327Frame | None:
    """Parse one ELM327 monitor line (headers on, spaces on) into a frame.

    Returns None for status text (``BUFFER FULL``, ``NO DATA``, ``?``...) and
    for frames the adapter flagged as corrupt (``<RX ERROR``, ``<DATA ERROR``).
    """
    if "<" in line:
        return None
    tokens = line.split()
    if not tokens or len(tokens[0]) != 3:
        return None
    try:
        can_id = int(tokens[0], 16)
        data_tokens = tokens[1:]
        if len(data_tokens) > 8 or any(len(t) != 2 for t in data_tokens):
            return None
        data = bytes(int(t, 16) for t in data_tokens)
    except ValueError:
        return None
    return Elm327Frame(can_id, data)


def compute_filter_mask(ids: set[int] | None) -> tuple[int, int]:
    """Return an 11-bit (filter, mask) pair that passes every ID in ``ids``.

    The ELM327 accepts a frame when ``id & mask == filter & mask``.  The mask
    keeps only the bits all IDs share, so the result is the tightest single
    filter covering the set — a superset of ``ids`` when they differ widely.
    ``None`` or an empty set yields (0, 0): accept everything.
    """
    if not ids:
        return 0, 0
    base = min(ids)
    mask = 0x7FF
    for can_id in ids:
        mask &= ~(can_id ^ base) & 0x7FF
    return base & mask, mask


def find_elm327_ports() -> list[dict[str, str]]:
    """Find serial ports that look like paired ELM327 Bluetooth adapters.

    Matches Bluetooth serial ports (no USB VID) whose name or description
    contains a known adapter name, plus every Linux ``/dev/rfcomm*`` binding.
    On macOS only the ``/dev/cu.*`` callout devices are returned, since the
    ``/dev/tty.*`` twins block on open waiting for carrier detect.
    Returns a list of dicts with keys: port, description.
    """
    ports = []
    for info in sorted(list_ports.comports(), key=lambda p: p.device):
        if info.vid is not None:
            continue  # USB device — CANable or a USB ELM327 (pass --port)
        if sys.platform == "darwin" and not info.device.startswith("/dev/cu."):
            continue
        name = Path(info.device).name
        desc = info.description or ""
        if _NOT_ELM.search(name):
            continue
        if (
            info.device.startswith("/dev/rfcomm")
            or _ELM_NAME.search(name)
            or _ELM_NAME.search(desc)
        ):
            ports.append({"port": info.device, "description": desc or name})
    return ports


class Elm327Bus:
    """CAN bus reader/writer for an ELM327 adapter.

    Provides the same ``recv``/``send``/``shutdown`` surface as the other bus
    classes so the TUI can treat it interchangeably.  ``recv`` runs on the
    TUI's reader thread while ``send``/``set_filter`` may be called from
    other threads; a lock serialises access to the serial link and interrupts
    monitor mode for the duration of each command.
    """

    def __init__(
        self,
        port: str | None = None,
        baudrate: int = ELM327_DEFAULT_BAUD,
        *,
        transport=None,
    ):
        if transport is None:
            import serial

            transport = serial.Serial(port, baudrate=baudrate, timeout=0.05)
        self.port = port
        self._ser = transport
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._cmd_waiting = threading.Event()
        self._pending: deque[Elm327Frame] = deque()
        self._monitoring = False
        self._filter_ids: set[int] | None = None
        self.version = ""
        self.overflows = 0  # BUFFER FULL events since connect
        try:
            self._initialise()
        except Exception:
            self._ser.close()
            raise

    # ── public API ────────────────────────────────────────────────────────

    def recv(self, timeout: float = 2.0) -> Elm327Frame | None:
        """Return the next monitored frame, or None if none arrives in time."""
        deadline = time.monotonic() + timeout
        while True:
            if self._cmd_waiting.is_set():
                # Let a pending send/set_filter grab the link.
                if time.monotonic() >= deadline:
                    return None
                time.sleep(0.01)
                continue
            with self._lock:
                if self._pending:
                    return self._pending.popleft()
                if not self._monitoring:
                    self._write("ATMA\r")
                    self._monitoring = True
                line = self._read_line(min(deadline, time.monotonic() + 0.1))
                if line is _PROMPT:
                    # Monitor mode ended (BUFFER FULL or adapter reset);
                    # the next pass restarts it.
                    self._monitoring = False
                elif line:
                    if "BUFFER FULL" in line:
                        self.overflows += 1
                    frame = parse_monitor_line(line)
                    if frame is not None:
                        return frame
            if time.monotonic() >= deadline:
                return None

    def send(self, arbitration_id: int, data: bytes, response_id: int | None = None) -> None:
        """Transmit one 11-bit CAN frame.

        ``response_id`` sets the adapter's receive filter while it waits for
        a reply, so the reply is returned by the next ``recv`` call.
        """
        if len(data) > 8:
            raise ValueError("CAN frame data is limited to 8 bytes")
        with self._exclusive():
            self._command(f"ATSH{arbitration_id:03X}")
            if response_id is not None:
                self._command(f"ATCRA{response_id:03X}")
            try:
                lines = self._command(data.hex().upper(), timeout=3.0, parse_frames=True)
            finally:
                self._apply_filter()
        for line in lines:
            if line == "?" or "ERROR" in line:
                raise Elm327Error(f"Adapter failed to send frame: {line}")

    def set_filter(self, ids: set[int] | None) -> None:
        """Restrict monitoring to frames matching ``ids`` (None = all frames)."""
        with self._exclusive():
            self._filter_ids = set(ids) if ids else None
            self._apply_filter()

    def read_voltage(self) -> str:
        """Return the OBD-port supply voltage reported by ``ATRV`` (e.g. '12.6V')."""
        with self._exclusive():
            lines = self._command("ATRV")
        return next((line for line in lines if line.upper().endswith("V")), "")

    def shutdown(self) -> None:
        try:
            with self._exclusive():
                self._stop_monitor()
        except Exception:
            pass
        finally:
            self._ser.close()

    # ── internals ─────────────────────────────────────────────────────────

    def _initialise(self) -> None:
        # The adapter may still be monitoring from a previous session:
        # any character stops it, then wait for the prompt.
        self._write("\r")
        self._read_until_prompt(1.0)
        reset = self._command("ATZ", timeout=5.0)
        self.version = next((line for line in reset if "ELM" in line.upper()), "")
        if not self.version:
            raise Elm327Error(f"No ELM327 identification (got {reset!r})")
        for cmd in (
            "ATE0",  # echo off
            "ATL0",  # no linefeeds
            "ATS1",  # spaces between bytes
            "ATH1",  # show CAN IDs
            "ATAL",  # allow 8-byte frames
            "ATCAF0",  # raw frames: no ISO-TP formatting
            f"ATSP{ELM327_PROTOCOL}",
        ):
            resp = self._command(cmd)
            if not any("OK" in line for line in resp):
                raise Elm327Error(f"{cmd} rejected by adapter: {resp!r}")
        self._apply_filter()

    @contextmanager
    def _exclusive(self):
        """Hold the serial link with monitor mode stopped."""
        self._cmd_waiting.set()
        try:
            with self._lock:
                self._cmd_waiting.clear()
                self._stop_monitor()
                yield
        finally:
            self._cmd_waiting.clear()

    def _apply_filter(self) -> None:
        flt, mask = compute_filter_mask(self._filter_ids)
        self._command(f"ATCF{flt:03X}")
        self._command(f"ATCM{mask:03X}")

    def _stop_monitor(self) -> None:
        if not self._monitoring:
            return
        self._write("\r")
        lines = self._read_until_prompt(1.0) or []
        self._queue_frames(lines)
        self._monitoring = False

    def _command(
        self, cmd: str, timeout: float = 1.0, parse_frames: bool = False
    ) -> list[str]:
        self._write(cmd + "\r")
        lines = self._read_until_prompt(timeout)
        if lines is None:
            raise Elm327Error(f"Timed out waiting for response to {cmd}")
        if parse_frames:
            self._queue_frames(lines)
        return lines

    def _queue_frames(self, lines: list[str]) -> None:
        for line in lines:
            frame = parse_monitor_line(line)
            if frame is not None:
                self._pending.append(frame)

    def _write(self, text: str) -> None:
        self._ser.write(text.encode("ascii"))

    def _fill(self) -> None:
        waiting = getattr(self._ser, "in_waiting", 0)
        chunk = self._ser.read(max(1, waiting))
        if chunk:
            self._buf += chunk

    def _read_line(self, deadline: float):
        """Return the next CR-terminated line, _PROMPT on '>', or None on timeout."""
        while True:
            for i, byte in enumerate(self._buf):
                if byte in (0x0D, 0x0A):
                    line = self._buf[:i].decode("ascii", "replace").strip()
                    del self._buf[: i + 1]
                    return line
                if byte == 0x3E:  # '>'
                    del self._buf[: i + 1]
                    return _PROMPT
            if time.monotonic() >= deadline:
                return None
            self._fill()

    def _read_until_prompt(self, timeout: float) -> list[str] | None:
        """Collect non-empty lines up to the '>' prompt; None on timeout."""
        deadline = time.monotonic() + timeout
        lines: list[str] = []
        while True:
            line = self._read_line(deadline)
            if line is None:
                return None
            if line is _PROMPT:
                return lines
            if line:
                lines.append(line)
