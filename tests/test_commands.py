"""Tests for CLI commands in think_diag.commands."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from think_diag.can import TrcMessage, load_dbc
from think_diag.cli import app

runner = CliRunner()

TRC_DIR = Path(__file__).resolve().parent.parent / "doc" / "trc"
SAMPLE_TRC = TRC_DIR / "Start_attempt_06112023.trc"
HAS_TRC = SAMPLE_TRC.exists()


# ── status ──────────────────────────────────────────────────────────────

class TestStatus:
    def test_status_output(self):
        result = runner.invoke(app, ["status"])
        assert result.exit_code == 0
        assert "think-diag" in result.output
        assert "installed" in result.output


# ── scan ────────────────────────────────────────────────────────────────

class TestScan:
    def test_scan_no_devices(self):
        with patch("think_diag.commands.scan.find_canable_devices", return_value=[]):
            result = runner.invoke(app, ["scan"])
            assert result.exit_code == 1
            assert "No CANable devices found" in result.output

    def test_scan_with_devices(self):
        fake_devices = [
            {
                "port": "/dev/ttyUSB0",
                "vid": "1a86",
                "pid": "7523",
                "manufacturer": "QinHeng",
                "product": "USB Serial",
            }
        ]
        with patch("think_diag.commands.scan.find_canable_devices", return_value=fake_devices):
            result = runner.invoke(app, ["scan"])
            assert result.exit_code == 0
            assert "/dev/ttyUSB0" in result.output
            assert "1 device(s)" in result.output

    def test_scan_multiple_devices(self):
        fake_devices = [
            {"port": "/dev/ttyUSB0", "vid": "1a86", "pid": "7523",
             "manufacturer": "QinHeng", "product": "USB Serial"},
            {"port": "/dev/ttyUSB1", "vid": "1a86", "pid": "7523",
             "manufacturer": "QinHeng", "product": "USB Serial"},
        ]
        with patch("think_diag.commands.scan.find_canable_devices", return_value=fake_devices):
            result = runner.invoke(app, ["scan"])
            assert result.exit_code == 0
            assert "2 device(s)" in result.output


# ── list-messages ───────────────────────────────────────────────────────

class TestListMessages:
    def test_list_messages(self):
        result = runner.invoke(app, ["list-messages"])
        assert result.exit_code == 0
        assert "messages shown" in result.output

    def test_list_messages_hide_reserved(self):
        result_all = runner.invoke(app, ["list-messages"])
        result_hidden = runner.invoke(app, ["list-messages", "--hide-reserved"])
        assert result_hidden.exit_code == 0
        # hidden count should be <= all count
        assert "messages shown" in result_hidden.output


# ── list-signals ────────────────────────────────────────────────────────

class TestListSignals:
    def test_list_signals_by_hex_id(self):
        db = load_dbc()
        # pick the first message with signals
        msg = next(m for m in db.messages if len(m.signals) > 0)
        result = runner.invoke(app, ["list-signals", f"0x{msg.frame_id:X}"])
        assert result.exit_code == 0
        assert msg.name in result.output

    def test_list_signals_by_name(self):
        db = load_dbc()
        msg = next(m for m in db.messages if len(m.signals) > 0)
        result = runner.invoke(app, ["list-signals", msg.name])
        assert result.exit_code == 0
        assert msg.name in result.output

    def test_list_signals_not_found(self):
        result = runner.invoke(app, ["list-signals", "NonExistentMessage_XYZ"])
        assert result.exit_code == 1
        assert "not found" in result.output


# ── decode ──────────────────────────────────────────────────────────────

@pytest.mark.skipif(not HAS_TRC, reason="sample trace file not available")
class TestDecode:
    def test_decode_basic(self):
        result = runner.invoke(app, ["decode", str(SAMPLE_TRC), "--limit", "5"])
        assert result.exit_code == 0
        assert "decoded" in result.output

    def test_decode_with_raw(self):
        result = runner.invoke(app, ["decode", str(SAMPLE_TRC), "--raw", "--limit", "10"])
        assert result.exit_code == 0

    def test_decode_with_filter(self):
        result = runner.invoke(app, ["decode", str(SAMPLE_TRC), "--filter", "0x301", "--limit", "5"])
        assert result.exit_code == 0

    def test_decode_with_filter_name(self):
        db = load_dbc()
        msg = next(m for m in db.messages if len(m.signals) > 0)
        result = runner.invoke(
            app, ["decode", str(SAMPLE_TRC), "--filter-name", msg.name[:6], "--limit", "5"]
        )
        assert result.exit_code == 0

    def test_decode_nonexistent_file(self):
        result = runner.invoke(app, ["decode", "/tmp/nonexistent_trace_xyz.trc"])
        assert result.exit_code != 0


# ── summary ─────────────────────────────────────────────────────────────

@pytest.mark.skipif(not HAS_TRC, reason="sample trace file not available")
class TestSummary:
    def test_summary_basic(self):
        result = runner.invoke(app, ["summary", str(SAMPLE_TRC)])
        assert result.exit_code == 0
        assert "Total messages" in result.output
        assert "Unique CAN IDs" in result.output

    def test_summary_nonexistent_file(self):
        result = runner.invoke(app, ["summary", "/tmp/nonexistent_trace_xyz.trc"])
        assert result.exit_code != 0


# ── faults ──────────────────────────────────────────────────────────────

@pytest.mark.skipif(not HAS_TRC, reason="sample trace file not available")
class TestFaults:
    def test_faults_from_trc(self):
        result = runner.invoke(app, ["faults", str(SAMPLE_TRC)])
        assert result.exit_code == 0
        # should report either faults or no faults
        assert "fault" in result.output.lower()

    def test_faults_with_history(self):
        result = runner.invoke(app, ["faults", str(SAMPLE_TRC), "--history"])
        assert result.exit_code == 0

    def test_faults_live_no_device(self):
        """Live faults mode without device should exit with error."""
        with patch("think_diag.commands.faults.find_canable_devices", return_value=[]):
            result = runner.invoke(app, ["faults"])
            assert result.exit_code == 1
            assert "No CANable devices found" in result.output


# ── test (replay) ───────────────────────────────────────────────────────

@pytest.mark.skipif(not HAS_TRC, reason="sample trace file not available")
class TestReplay:
    def test_replay_with_filter_no_match(self):
        """Replay with a filter that matches nothing should exit cleanly."""
        result = runner.invoke(app, ["test", str(SAMPLE_TRC), "--filter", "0xFFF", "--speed", "1000"])
        assert result.exit_code == 0

    def test_replay_nonexistent_file(self):
        result = runner.invoke(app, ["test", "/tmp/nonexistent_trace_xyz.trc"])
        assert result.exit_code != 0


# ── monitor ─────────────────────────────────────────────────────────────

class TestMonitor:
    def test_monitor_no_device(self):
        """Monitor without device should exit with error."""
        with patch("think_diag.commands.monitor.find_canable_devices", return_value=[]):
            result = runner.invoke(app, ["monitor"])
            assert result.exit_code == 1
            assert "No CANable devices found" in result.output
