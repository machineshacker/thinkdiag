"""Tests for the TUI module."""

from pathlib import Path
from unittest.mock import patch

import pytest
from textual.widgets import Button, DataTable, RichLog, Static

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


class TestLiveDataButton:
    """Tests for the Live Data button — regression for crash when switching views."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_live_data_then_other_view(self):
        """Clicking Live Data then another button must not crash the app.

        Regression: _replay_trc worker was not cancelled when switching to
        table views in trc mode, flooding call_from_thread and making the
        UI unresponsive.
        """
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test() as pilot:
            # Click Live Data — starts the replay worker.
            await pilot.click("#btn-live")
            await pilot.pause()

            # A RichLog should be mounted for the live view.
            app.query_one("#live-log", RichLog)

            # Now switch to Errors — this should cancel the replay worker
            # and mount a DataTable without crashing.
            await pilot.click("#btn-errors")
            await pilot.pause()

            # The DataTable should now be visible.
            app.query_one("#data-table", DataTable)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_live_data_cancels_previous_worker(self):
        """Clicking Live Data twice must not leave orphan workers."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test() as pilot:
            await pilot.click("#btn-live")
            await pilot.pause()

            # Click Live Data again — old worker should be cancelled.
            await pilot.click("#btn-live")
            await pilot.pause()

            # App should still be responsive; RichLog should exist.
            app.query_one("#live-log", RichLog)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_all_buttons_load_after_live_data(self):
        """Every sidebar button should render content after Live Data was active."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(120, 40)) as pilot:
            # Start with Live Data.
            await pilot.click("#btn-live")
            await pilot.pause()

            # Cycle through every other button.
            for btn_id in (
                "#btn-errors", "#btn-bms", "#btn-pcu",
                "#btn-charge", "#btn-perf", "#btn-warn", "#btn-conn",
            ):
                await pilot.click(btn_id)
                await pilot.pause()

                # Content area should have children (not be empty).
                content = app.query_one("#content")
                assert len(content.children) > 0, (
                    f"Content area empty after clicking {btn_id}"
                )
