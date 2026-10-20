"""Tests for ELM327 adapter support, driven against an emulated adapter."""

import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from think_diag.can import (
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    connect_bus,
    send_can_frame,
)
from think_diag.elm327 import (
    Elm327Bus,
    Elm327Error,
    compute_filter_mask,
    find_elm327_ports,
    parse_monitor_line,
)


class FakeElm:
    """Pyserial-like transport emulating an ELM327 in the configuration
    Elm327Bus uses (echo off after ATE0, headers on, spaces on)."""

    def __init__(self, monitor_lines=(), responses=None, identify=True):
        self.monitor_lines = list(monitor_lines)  # emitted one per read while in ATMA
        self.responses = responses or {}  # hex payload -> list of reply lines
        self.identify = identify
        self.commands: list[str] = []
        self.sent: list[tuple[int, str]] = []
        self.closed = False
        self.monitoring = False
        self.header = 0x7DF
        self._in = ""
        self._out = bytearray()
        self._lock = threading.Lock()

    # pyserial surface
    @property
    def in_waiting(self):
        return len(self._out)

    def write(self, data: bytes) -> None:
        with self._lock:
            if self.monitoring:
                # Any character interrupts monitor mode.
                self.monitoring = False
                self._out += b"STOPPED\r\r>"
                data = data.lstrip(b"\r")
            self._in += data.decode()
            while "\r" in self._in:
                cmd, self._in = self._in.split("\r", 1)
                if cmd:
                    self._handle(cmd.strip().upper())
                else:
                    self._out += b">"

    def read(self, n: int = 1) -> bytes:
        with self._lock:
            if not self._out and self.monitoring and self.monitor_lines:
                line = self.monitor_lines.pop(0)
                if line.endswith(">"):
                    self.monitoring = False  # e.g. BUFFER FULL ends ATMA
                    self._out += line.encode()
                else:
                    self._out += (line + "\r").encode()
            chunk = bytes(self._out[:n])
            del self._out[:n]
        if not chunk:
            time.sleep(0.002)
        return chunk

    def close(self) -> None:
        self.closed = True

    def _reply(self, *lines: str) -> None:
        self._out += ("".join(f"{line}\r" for line in lines) + "\r>").encode()

    def _handle(self, cmd: str) -> None:
        self.commands.append(cmd)
        if cmd == "ATZ":
            self._reply("ELM327 v1.5" if self.identify else "")
        elif cmd == "ATRV":
            self._reply("12.6V")
        elif cmd == "ATMA":
            self.monitoring = True
        elif cmd.startswith("ATSH"):
            self.header = int(cmd[4:], 16)
            self._reply("OK")
        elif cmd.startswith("AT"):
            self._reply("OK")
        else:
            self.sent.append((self.header, cmd))
            self._reply(*self.responses.get(cmd, ["NO DATA"]))


def make_bus(**kwargs) -> tuple[Elm327Bus, FakeElm]:
    fake = FakeElm(**kwargs)
    return Elm327Bus(transport=fake), fake


# ── parsing ─────────────────────────────────────────────────────────────

class TestParseMonitorLine:
    def test_full_frame(self):
        f = parse_monitor_line("301 00 0F A0 12 34 56 78 9A")
        assert f.arbitration_id == 0x301
        assert f.data == bytes.fromhex("000FA0123456789A")

    def test_short_and_empty_frames(self):
        assert parse_monitor_line("61F 04 11").data == b"\x04\x11"
        assert parse_monitor_line("123").data == b""

    @pytest.mark.parametrize(
        "line",
        ["", "BUFFER FULL", "NO DATA", "?", "STOPPED", "CAN ERROR",
         "7E8 02 41 <RX ERROR", "301 00 11 22 33 44 55 66 77 88", "30G 00", "301 0F0"],
    )
    def test_rejects_non_frames(self, line):
        assert parse_monitor_line(line) is None


class TestComputeFilterMask:
    def test_all_pass_when_unfiltered(self):
        assert compute_filter_mask(None) == (0, 0)
        assert compute_filter_mask(set()) == (0, 0)

    def test_single_id_exact(self):
        assert compute_filter_mask({0x611}) == (0x611, 0x7FF)

    def test_adjacent_ids(self):
        assert compute_filter_mask({0x310, 0x311}) == (0x310, 0x7FE)

    def test_every_id_passes(self):
        ids = {0x263, 0x301, 0x302, 0x610, 0x611, 0x61F}
        flt, mask = compute_filter_mask(ids)
        assert all((i & mask) == (flt & mask) for i in ids)


# ── bus behaviour ───────────────────────────────────────────────────────

class TestElm327Bus:
    def test_initialisation(self):
        bus, fake = make_bus()
        assert bus.version == "ELM327 v1.5"
        for cmd in ("ATZ", "ATE0", "ATH1", "ATS1", "ATCAF0", "ATSP6", "ATCF000", "ATCM000"):
            assert cmd in fake.commands

    def test_init_fails_without_elm(self):
        fake = FakeElm(identify=False)
        with pytest.raises(Elm327Error):
            Elm327Bus(transport=fake)
        assert fake.closed

    def test_recv_monitors_and_skips_status_lines(self):
        bus, fake = make_bus(
            monitor_lines=["301 01 02 03", "<DATA ERROR", "611 AA BB"],
        )
        a = bus.recv(timeout=1.0)
        b = bus.recv(timeout=1.0)
        assert (a.arbitration_id, a.data) == (0x301, b"\x01\x02\x03")
        assert (b.arbitration_id, b.data) == (0x611, b"\xaa\xbb")
        assert fake.commands.count("ATMA") == 1
        assert bus.recv(timeout=0.05) is None

    def test_buffer_full_restarts_monitor(self):
        bus, fake = make_bus(monitor_lines=["BUFFER FULL\r\r>", "302 05"])
        frame = bus.recv(timeout=1.0)
        assert frame.arbitration_id == 0x302
        assert bus.overflows == 1
        assert fake.commands.count("ATMA") == 2

    def test_set_filter(self):
        bus, fake = make_bus(monitor_lines=["310 01", "311 02"])
        assert bus.recv(timeout=1.0).arbitration_id == 0x310
        bus.set_filter({0x310, 0x311})
        assert fake.commands[-2:] == ["ATCF310", "ATCM7FE"]
        assert bus.recv(timeout=1.0).arbitration_id == 0x311
        bus.set_filter(None)
        assert fake.commands[-2:] == ["ATCF000", "ATCM000"]

    def test_send_returns_reply_through_recv(self):
        bus, fake = make_bus(
            responses={"0411000000000000": ["61F 04 11 AA 00 00 00 00 00"]},
        )
        bus.set_filter({0x610, 0x611})
        bus.send(BMS_RESET_ID, BMS_RESET_DATA, response_id=BMS_RESET_ACK_ID)
        assert fake.sent == [(0x61E, "0411000000000000")]
        assert "ATCRA61F" in fake.commands
        # View filter restored after the send.
        assert fake.commands[-2:] == ["ATCF610", "ATCM7FE"]
        ack = bus.recv(timeout=1.0)
        assert ack.arbitration_id == BMS_RESET_ACK_ID
        assert ack.data == bytes.fromhex("0411AA0000000000")

    def test_send_rejected(self):
        bus, _ = make_bus(responses={"01": ["?"]})
        with pytest.raises(Elm327Error):
            bus.send(0x123, b"\x01")

    def test_send_too_long(self):
        bus, _ = make_bus()
        with pytest.raises(ValueError):
            bus.send(0x123, bytes(9))

    def test_read_voltage(self):
        bus, _ = make_bus()
        assert bus.read_voltage() == "12.6V"

    def test_send_while_reader_thread_runs(self):
        bus, fake = make_bus(monitor_lines=[f"301 {i:02X}" for i in range(200)])
        received = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                frame = bus.recv(timeout=0.1)
                if frame is not None:
                    received.append(frame)

        t = threading.Thread(target=reader)
        t.start()
        try:
            time.sleep(0.05)
            bus.send(0x61E, b"\x01")
            time.sleep(0.05)
        finally:
            stop.set()
            t.join(timeout=2)
        assert not t.is_alive()
        assert fake.sent == [(0x61E, "01")]
        assert received

    def test_shutdown_closes_transport(self):
        bus, fake = make_bus(monitor_lines=["301 01"])
        bus.recv(timeout=1.0)
        bus.shutdown()
        assert fake.closed
        assert not fake.monitoring


# ── discovery & selection ───────────────────────────────────────────────

def _port(device, vid=None, description="n/a"):
    return SimpleNamespace(device=device, vid=vid, pid=None, description=description)


class TestFindElm327Ports:
    def test_macos_bluetooth_ports(self):
        ports = [
            _port("/dev/cu.OBDII"),
            _port("/dev/tty.OBDII"),
            _port("/dev/cu.Bluetooth-Incoming-Port"),
            _port("/dev/cu.AirPods"),
            _port("/dev/cu.usbserial-1410", vid=0x1A86),
            _port("/dev/cu.Device", description="Vgate iCar2"),
        ]
        with patch("think_diag.elm327.list_ports.comports", return_value=ports), \
                patch("think_diag.elm327.sys.platform", "darwin"):
            found = [p["port"] for p in find_elm327_ports()]
        assert found == ["/dev/cu.Device", "/dev/cu.OBDII"]

    def test_linux_rfcomm(self):
        with patch(
            "think_diag.elm327.list_ports.comports",
            return_value=[_port("/dev/rfcomm0"), _port("/dev/ttyS0")],
        ), patch("think_diag.elm327.sys.platform", "linux"):
            assert [p["port"] for p in find_elm327_ports()] == ["/dev/rfcomm0"]


CANABLE = {"port": "/dev/cu.usbserial-1", "vid": "1a86", "pid": "7523",
           "manufacturer": "QinHeng", "product": "CH340"}
ELM_PORT = {"port": "/dev/cu.OBDII", "description": "OBDII"}


class TestConnectBus:
    def test_prefers_canable(self):
        with patch("think_diag.can.find_canable_devices", return_value=[CANABLE]), \
                patch("think_diag.can.open_bus", return_value="canbus") as ob, \
                patch("think_diag.can.Elm327Bus") as elm:
            bus, info = connect_bus()
        assert bus == "canbus"
        assert info["kind"] == "canable"
        ob.assert_called_once_with(CANABLE["port"], tty_baudrate=2_000_000)
        elm.assert_not_called()

    def test_falls_back_to_elm327(self):
        with patch("think_diag.can.find_canable_devices", return_value=[]), \
                patch("think_diag.can.find_elm327_ports", return_value=[ELM_PORT]), \
                patch("think_diag.can.Elm327Bus") as elm:
            elm.return_value.version = "ELM327 v2.1"
            bus, info = connect_bus()
        assert bus is elm.return_value
        assert info == {"kind": "elm327", "port": "/dev/cu.OBDII",
                        "description": "OBDII", "version": "ELM327 v2.1"}

    def test_tries_next_elm_candidate(self):
        second = {"port": "/dev/rfcomm1", "description": "rfcomm1"}
        with patch("think_diag.can.find_canable_devices", return_value=[]), \
                patch("think_diag.can.find_elm327_ports", return_value=[ELM_PORT, second]), \
                patch("think_diag.can.Elm327Bus",
                      side_effect=[Elm327Error("no reply"), MagicMock(version="v1.5")]):
            _, info = connect_bus()
        assert info["port"] == "/dev/rfcomm1"

    def test_all_elm_candidates_fail(self):
        with patch("think_diag.can.find_canable_devices", return_value=[]), \
                patch("think_diag.can.find_elm327_ports", return_value=[ELM_PORT]), \
                patch("think_diag.can.Elm327Bus", side_effect=Elm327Error("no reply")):
            with pytest.raises(ConnectionError, match="no reply"):
                connect_bus()

    def test_nothing_found(self):
        with patch("think_diag.can.find_canable_devices", return_value=[]), \
                patch("think_diag.can.find_elm327_ports", return_value=[]):
            with pytest.raises(ConnectionError, match="CANable device or paired ELM327"):
                connect_bus()

    def test_canable_only_does_not_fall_back(self):
        with patch("think_diag.can.find_canable_devices", return_value=[]), \
                patch("think_diag.can.Elm327Bus") as elm:
            with pytest.raises(ConnectionError, match="No CANable"):
                connect_bus("canable")
        elm.assert_not_called()

    def test_elm327_only_skips_canable(self):
        with patch("think_diag.can.find_canable_devices", return_value=[CANABLE]), \
                patch("think_diag.can.find_elm327_ports", return_value=[ELM_PORT]), \
                patch("think_diag.can.open_bus") as ob, \
                patch("think_diag.can.Elm327Bus") as elm:
            elm.return_value.version = "v1.5"
            _, info = connect_bus("elm327")
        assert info["kind"] == "elm327"
        ob.assert_not_called()

    def test_explicit_non_canable_port_uses_elm327(self):
        with patch("think_diag.can.find_canable_devices", return_value=[CANABLE]), \
                patch("think_diag.can.open_bus") as ob, \
                patch("think_diag.can.Elm327Bus") as elm:
            elm.return_value.version = "v1.5"
            _, info = connect_bus(port="/dev/rfcomm0")
        assert info["port"] == "/dev/rfcomm0"
        elm.assert_called_once_with("/dev/rfcomm0", baudrate=38_400)
        ob.assert_not_called()

    def test_unknown_interface(self):
        with pytest.raises(ValueError):
            connect_bus("pcan")


def test_send_can_frame_passes_response_id_to_elm327():
    bus = MagicMock(spec=Elm327Bus)
    send_can_frame(bus, BMS_RESET_ID, BMS_RESET_DATA, response_id=BMS_RESET_ACK_ID)
    bus.send.assert_called_once_with(
        BMS_RESET_ID, BMS_RESET_DATA, response_id=BMS_RESET_ACK_ID
    )
