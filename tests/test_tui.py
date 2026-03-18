"""Tests for the TUI module."""

from pathlib import Path
from unittest.mock import patch

import pytest

from think_diag.tui import (
    BMS_EDL_IDS,
    CHARGE_DISCHARGE_IDS,
    PERFORMANCE_IDS,
    PCU_IDS,
    WARNING_SIGNALS,
    ThinkDiagApp,
)

SAMPLE_TRC = Path(__file__).resolve().parent.parent / "doc" / "trc" / "Start_attempt_06112023.trc"


class TestTuiConstants:
    """Verify CAN ID sets cover the expected frame IDs."""

    def test_bms_edl_includes_core_ids(self):
        assert 768 in BMS_EDL_IDS   # BMS_StartUp      (0x300)
        assert 769 in BMS_EDL_IDS   # BMS_System_Data_0 (0x301)
        assert 1552 in BMS_EDL_IDS  # EDL_Data00        (0x610)
        assert 1553 in BMS_EDL_IDS  # EDL_Data01        (0x611)
        assert 1825 in BMS_EDL_IDS  # BMS_Diagnostic_Faults_1 (0x721)

    def test_pcu_ids(self):
        assert 784 in PCU_IDS  # PCU_Master_Command  (0x310)
        assert 785 in PCU_IDS  # PCU_Vehicle_Charge  (0x311)

    def test_charge_discharge_ids(self):
        assert 769 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_0 (0x301)
        assert 770 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_1 (0x302)
        assert 774 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_5 (0x306)

    def test_performance_ids(self):
        assert 769 in PERFORMANCE_IDS  # BMS_System_Data_0  (0x301)
        assert 770 in PERFORMANCE_IDS  # BMS_System_Data_1  (0x302)
        assert 611 in PERFORMANCE_IDS  # PCU_Information_0  (0x263)

    def test_warning_signals_defined(self):
        assert 612 in WARNING_SIGNALS  # PCU_Information_1  (0x264)
        assert "ABSWarningIndication" in WARNING_SIGNALS[612]
        assert "BrakeWarningIndication" in WARNING_SIGNALS[612]
        assert 772 in WARNING_SIGNALS  # BMS_System_Data_3
        assert 773 in WARNING_SIGNALS  # BMS_System_Data_4
        assert 771 in WARNING_SIGNALS  # BMS_System_Data_2

    def test_warning_signals_exclude_errors(self):
        """Warning signal lists should not contain fault/error keywords."""
        for sig_names in WARNING_SIGNALS.values():
            for name in sig_names:
                assert "Fault" not in name
                assert "Error" not in name


class TestThinkDiagApp:
    """Basic app instantiation tests."""

    def test_app_creation(self):
        app = ThinkDiagApp()
        assert app.TITLE == "Think-Diag"
        assert app.bus is None
        assert app.latest_values == {}
        assert app._trc_mode is False

    def test_app_with_dbc_path(self):
        app = ThinkDiagApp(dbc_path="/some/path.dbc")
        assert app.dbc_path == "/some/path.dbc"

    def test_app_trc_mode_flag(self):
        app = ThinkDiagApp(trc_path="/some/trace.trc")
        assert app._trc_mode is True
        assert app.trc_path == "/some/trace.trc"

    def test_connectivity_no_device(self):
        """find_canable_devices returning empty should be handled."""
        with patch("think_diag.tui.find_canable_devices", return_value=[]):
            app = ThinkDiagApp()
            assert app._ensure_bus() is False

    def test_trc_mode_skips_bus(self):
        """In trace mode, _ensure_bus is not required for table views."""
        app = ThinkDiagApp(trc_path="/some/trace.trc")
        # Bus is None but trc_mode means views don't need it.
        assert app.bus is None
        assert app._trc_mode is True


class TestTrcMode:
    """Tests for trace-file mode (requires sample .trc on disk)."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_trc_preloads_latest_values(self):
        """on_mount with a trc_path should populate latest_values."""
        from think_diag.can import load_dbc, parse_trc_file, decode_message

        db = load_dbc()
        messages = parse_trc_file(SAMPLE_TRC)
        # Simulate what on_mount does: decode every frame.
        latest: dict[int, tuple] = {}
        for msg in messages:
            result = decode_message(db, msg.can_id, msg.data)
            if result is not None:
                latest[msg.can_id] = result

        assert len(latest) > 0, "Sample trace should decode at least some messages"
        # Verify a known BMS frame ID is present (0x301 = 769).
        assert 769 in latest or 770 in latest, "Expected BMS data in sample trace"

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_format_decoded_msg(self):
        """_format_decoded_msg should include message name and time."""
        from think_diag.can import load_dbc

        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()

        text = app._format_decoded_msg(
            can_id=769,
            data=b"\x00" * 8,
            name="BMS_System_Data_0",
            decoded={"sys_voltage": 0.0},
            time_ms=42.5,
        )
        assert "BMS_System_Data_0" in text
        assert "42.5 ms" in text
        assert "sys_voltage" in text

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_format_decoded_msg_no_time(self):
        """Without time_ms the timestamp prefix should be absent."""
        from think_diag.can import load_dbc

        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()

        text = app._format_decoded_msg(
            can_id=769,
            data=b"\x00" * 8,
            name="BMS_System_Data_0",
            decoded={"sys_voltage": 0.0},
        )
        assert "ms" not in text
        assert "BMS_System_Data_0" in text
