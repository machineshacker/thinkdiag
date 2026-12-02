"""Tests for CAN trace parsing and decoding."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from think_diag.can import (
    BMS_RESET_ACK_DATA,
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    BinarySerialBus,
    count_binary_frames,
    detect_bus_protocol,
    CANABLE_USB_PID,
    CANABLE_USB_PID_CLONES,
    CANABLE_USB_VID,
    CANABLE_USB_VID_PID,
    TrcMessage,
    decode_message,
    find_canable_devices,
    find_dbc,
    load_dbc,
    parse_filter_ids,
    parse_trc_line,
    parse_trc_file,
    send_can_frame,
)
# Use a real trace file from doc/trc for integration tests
TRC_DIR = Path(__file__).resolve().parent.parent / "doc" / "trc"
SAMPLE_TRC = TRC_DIR / "Start_attempt_06112023.trc"


class TestParseTrcLine:
    def test_valid_line(self):
        line = "     1)       5.0  Rx   0202  8  00 00 00 00 00 00 00 00"
        result = parse_trc_line(line)
        assert result is not None
        assert result.msg_num == 1
        assert result.time_ms == 5.0
        assert result.direction == "Rx"
        assert result.can_id == 0x202
        assert result.dlc == 8
        assert result.data == b"\x00\x00\x00\x00\x00\x00\x00\x00"

    def test_comment_line(self):
        assert parse_trc_line(";  comment") is None

    def test_empty_line(self):
        assert parse_trc_line("") is None
        assert parse_trc_line("   ") is None

    def test_header_line(self):
        assert parse_trc_line(";$FILEVERSION=1.1") is None

    def test_hex_data(self):
        line = "   10)     100.5  Tx   0301  8  FF A0 12 34 56 78 9A BC"
        result = parse_trc_line(line)
        assert result is not None
        assert result.can_id == 0x301
        assert result.data == bytes([0xFF, 0xA0, 0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC])


class TestParseFilterIds:
    def test_decimal(self):
        assert parse_filter_ids("769,770,771") == {769, 770, 771}

    def test_hex(self):
        assert parse_filter_ids("0x301,0x302") == {0x301, 0x302}

    def test_mixed(self):
        assert parse_filter_ids("769,0x302") == {769, 0x302}


class TestFindCanableDevices:
    def _make_port(self, device, vid, pid, manufacturer=None, description=None):
        p = MagicMock()
        p.device = device
        p.vid = vid
        p.pid = pid
        p.manufacturer = manufacturer
        p.description = description
        return p

    def test_returns_matching_device(self):
        port = self._make_port(
            "/dev/cu.usbserial-110",
            CANABLE_USB_VID,
            CANABLE_USB_PID,
            manufacturer=None,
            description="USB Serial",
        )
        with patch("think_diag.can.list_ports.comports", return_value=[port]):
            devices = find_canable_devices()
        assert len(devices) == 1
        assert devices[0]["port"] == "/dev/cu.usbserial-110"
        assert devices[0]["vid"] == "1a86"
        assert devices[0]["pid"] == "7523"
        assert devices[0]["product"] == "USB Serial"
        assert devices[0]["manufacturer"] == "Unknown"

    def test_skips_non_matching_device(self):
        port = self._make_port("/dev/ttyUSB0", 0x0403, 0x6001)  # FTDI, not CH340
        with patch("think_diag.can.list_ports.comports", return_value=[port]):
            devices = find_canable_devices()
        assert devices == []

    def test_returns_empty_when_no_ports(self):
        with patch("think_diag.can.list_ports.comports", return_value=[]):
            devices = find_canable_devices()
        assert devices == []

    def test_multiple_ports_filters_correctly(self):
        canable = self._make_port("/dev/cu.usbserial-110", CANABLE_USB_VID, CANABLE_USB_PID)
        other = self._make_port("/dev/cu.Bluetooth-Incoming-Port", None, None)
        with patch("think_diag.can.list_ports.comports", return_value=[canable, other]):
            devices = find_canable_devices()
        assert len(devices) == 1
        assert devices[0]["port"] == "/dev/cu.usbserial-110"

    def test_vid_pid_constants(self):
        """Verify VID/PID constants match the expected CANable CH340 values."""
        assert CANABLE_USB_VID == 0x1A86
        assert CANABLE_USB_PID == 0x7523
        assert CANABLE_USB_VID_PID == "1a86:7523"

    def test_matches_ch340_clone_pids(self):
        """Common CH340/CH341 clone PIDs should also be detected."""
        for pid in CANABLE_USB_PID_CLONES:
            port = self._make_port("/dev/cu.usbserial-clone", CANABLE_USB_VID, pid)
            with patch("think_diag.can.list_ports.comports", return_value=[port]):
                devices = find_canable_devices()
            assert len(devices) == 1
            assert devices[0]["pid"] == f"{pid:04x}"

    def test_skips_matching_pid_wrong_vendor(self):
        """A CH340 PID under a different vendor ID should not match."""
        port = self._make_port("/dev/cu.usbserial-other", 0x0403, 0x7523)
        with patch("think_diag.can.list_ports.comports", return_value=[port]):
            devices = find_canable_devices()
        assert devices == []

    def test_real_device_detected(self):
        """Integration test: finds the physical CANable device when connected.

        Skipped automatically when no CANable device is present.
        """
        devices = find_canable_devices()
        if not devices:
            pytest.skip("No CANable device connected")
        assert devices[0]["vid"] == "1a86"
        assert devices[0]["pid"] == "7523"
        assert Path(devices[0]["port"]).exists()


class TestDbc:
    def test_find_dbc(self):
        path = find_dbc()
        assert path.exists()
        assert path.name == "ThinkCAN.dbc"

    def test_load_dbc(self):
        db = load_dbc()
        assert len(db.messages) > 0


@pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample trace file not available")
class TestIntegration:
    def test_parse_trc_file(self):
        messages = parse_trc_file(SAMPLE_TRC)
        assert len(messages) > 0
        assert all(isinstance(m, TrcMessage) for m in messages)

    def test_decode_message(self):
        db = load_dbc()
        messages = parse_trc_file(SAMPLE_TRC)
        decoded_any = False
        for msg in messages[:100]:
            result = decode_message(db, msg.can_id, msg.data)
            if result is not None:
                name, signals = result
                assert isinstance(name, str)
                assert isinstance(signals, dict)
                decoded_any = True
        assert decoded_any


class TestBmsResetConstants:
    def test_reset_ids(self):
        assert BMS_RESET_ID == 0x61E
        assert BMS_RESET_ACK_ID == 0x61F

    def test_reset_data(self):
        assert BMS_RESET_DATA == bytes([0x04, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])

    def test_ack_data(self):
        assert BMS_RESET_ACK_DATA == bytes([0x04, 0x11, 0xAA, 0x00, 0x00, 0x00, 0x00, 0x00])

    def test_binary_bus_send_builds_correct_frame(self):
        """BinarySerialBus.send should produce the correct AA…55 frame."""
        mock_serial = MagicMock()
        with patch("serial.Serial", return_value=mock_serial):
            bus = BinarySerialBus("/dev/null")
        bus.send(0x61E, bytes([0x04, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]))
        written = mock_serial.write.call_args[0][0]
        assert written[0] == 0xAA         # start
        assert written[1] & 0x0F == 8     # DLC
        assert written[2] == 0x1E         # ID low byte
        assert written[3] == 0x06         # ID high byte
        assert written[-1] == 0x55        # end
        assert written[4:12] == bytes([0x04, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])

    def test_send_can_frame_slcan(self):
        """send_can_frame with a python-can bus should call bus.send()."""
        mock_bus = MagicMock()
        send_can_frame(mock_bus, 0x61E, BMS_RESET_DATA)
        mock_bus.send.assert_called_once()
        msg = mock_bus.send.call_args[0][0]
        assert msg.arbitration_id == 0x61E
        assert msg.data == BMS_RESET_DATA


def _binary_frame(can_id: int, data: bytes) -> bytes:
    return bytes([0xAA, 0xC0 | len(data), can_id & 0xFF, can_id >> 8, *data, 0x55])


class TestBinaryProtocolDetection:
    STREAM = b"".join(_binary_frame(0x300 + i, bytes(8)) for i in range(5))

    def test_counts_frames(self):
        assert count_binary_frames(self.STREAM) == 5

    def test_garbage_has_no_frames(self):
        # Wrong-baud noise: plenty of 0xAA/0x55 bytes but no valid framing.
        assert count_binary_frames(bytes([0xAA, 0x12, 0x55, 0xAA, 0x55] * 20)) == 0

    def test_requested_baud_used_when_it_works(self):
        with patch("think_diag.can._sniff", return_value=self.STREAM) as sniff:
            assert detect_bus_protocol("/dev/x", 2_000_000) == ("binary", 2_000_000)
        sniff.assert_called_once()

    def test_falls_back_to_other_baud(self):
        """macOS CH340 case: 2 Mbaud reads garbage, 4 Mbaud reads frames."""
        def sniff(port, baud):
            return self.STREAM if baud == 4_000_000 else bytes([0xB8, 0x0A] * 50)
        with patch("think_diag.can._sniff", side_effect=sniff):
            assert detect_bus_protocol("/dev/x", 2_000_000) == ("binary", 4_000_000)

    def test_silent_port_is_slcan(self):
        with patch("think_diag.can._sniff", return_value=b"") as sniff:
            assert detect_bus_protocol("/dev/x", 2_000_000) == ("slcan", 2_000_000)
        sniff.assert_called_once()


class TestBinarySerialBusRecv:
    def _bus(self, chunks):
        ser = MagicMock()
        ser.in_waiting = 0
        pending = list(chunks)
        ser.read.side_effect = lambda n: pending.pop(0) if pending else b""
        with patch("serial.Serial", return_value=ser):
            return BinarySerialBus("/dev/null"), ser

    def test_returns_all_buffered_frames_without_reading_again(self):
        stream = b"".join(_binary_frame(0x100 + i, bytes([i] * 8)) for i in range(4))
        bus, ser = self._bus([stream])
        ids = [bus.recv(timeout=0.1).arbitration_id for _ in range(4)]
        assert ids == [0x100, 0x101, 0x102, 0x103]
        assert ser.read.call_count == 1

    def test_frame_split_across_reads(self):
        frame = _binary_frame(0x251, bytes(range(8)))
        bus, _ = self._bus([frame[:5], frame[5:]])
        got = bus.recv(timeout=0.5)
        assert got.arbitration_id == 0x251 and got.data == bytes(range(8))

    def test_timeout_returns_none(self):
        bus, _ = self._bus([])
        assert bus.recv(timeout=0.05) is None
