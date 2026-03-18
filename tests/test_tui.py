"""Tests for the TUI module."""

from pathlib import Path
from unittest.mock import patch

import pytest
from textual.widgets import Button, DataTable, RichLog, Static

from think_diag.can import (
    find_warning_signals,
    is_warning_active,
    load_dbc,
)
from think_diag.tui import (
    ABS_IDS,
    BMS_EDL_IDS,
    CAR_STATUS_IDS,
    CDCM_IDS,
    CHARGE_DISCHARGE_IDS,
    PERFORMANCE_IDS,
    PCU_IDS,
    POWER_STEERING_IDS,
    RCM_IDS,
    TPMS_IDS,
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
        assert 514 in PCU_IDS  # PCU_Torque          (0x202)
        assert 593 in PCU_IDS  # PCU_Immo            (0x251)
        assert 611 in PCU_IDS  # PCU_Information_0   (0x263)
        assert 612 in PCU_IDS  # PCU_Information_1   (0x264)
        assert 613 in PCU_IDS  # PCU_Information_2   (0x265)
        assert 784 in PCU_IDS  # PCU_Master_Command  (0x310)
        assert 785 in PCU_IDS  # PCU_Vehicle_Charge  (0x311)
        assert 849 in PCU_IDS  # PCU_LogInResponse   (0x351)
        assert 850 in PCU_IDS  # PCU_ChargerCmd      (0x352)

    def test_charge_discharge_ids(self):
        assert 769 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_0 (0x301)
        assert 770 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_1 (0x302)
        assert 774 in CHARGE_DISCHARGE_IDS  # BMS_System_Data_5 (0x306)
        assert 850 in CHARGE_DISCHARGE_IDS  # PCU_ChargerCmd    (0x352)
        assert 851 in CHARGE_DISCHARGE_IDS  # CHG_Status1       (0x353)
        assert 852 in CHARGE_DISCHARGE_IDS  # CHG_Status2       (0x354)
        assert 853 in CHARGE_DISCHARGE_IDS  # CHG_Errors        (0x355)

    def test_performance_ids(self):
        assert 769 in PERFORMANCE_IDS  # BMS_System_Data_0  (0x301)
        assert 770 in PERFORMANCE_IDS  # BMS_System_Data_1  (0x302)
        assert 611 in PERFORMANCE_IDS  # PCU_Information_0  (0x263)

    def test_car_status_ids(self):
        assert 1088 in CAR_STATUS_IDS  # VCU_Status        (0x440)
        assert 1120 in CAR_STATUS_IDS  # RCM_Status        (0x460)
        assert 1173 in CAR_STATUS_IDS  # PAS_Status        (0x495)
        assert 1200 in CAR_STATUS_IDS  # ABS_Brake_2       (0x4B0)
        assert 851 in CAR_STATUS_IDS   # CHG_Status1       (0x353)
        assert 769 in CAR_STATUS_IDS   # BMS_System_Data_0 (0x301)

    def test_power_steering_ids(self):
        assert 277 in POWER_STEERING_IDS  # PAS_Version (0x115)

    def test_abs_ids(self):
        assert 528 in ABS_IDS  # ABS_Brake_1 (0x210)

    def test_tpms_ids(self):
        assert 836 in TPMS_IDS  # TPMS_Wheel_Pressure  (0x344)
        assert 837 in TPMS_IDS  # TPMS_Status_and_HMI  (0x345)
        assert 838 in TPMS_IDS  # TPMS_Debug           (0x346)

    def test_rcm_ids(self):
        assert 35 in RCM_IDS    # RCM_Event          (0x023)
        assert 1025 in RCM_IDS  # RAC_Status         (0x401)
        assert 1026 in RCM_IDS  # RAC_CarShareStatus (0x402)
        assert 1027 in RCM_IDS  # RAC_Time           (0x403)
        assert 1028 in RCM_IDS  # RAC_Information    (0x404)
        assert 1029 in RCM_IDS  # RAC_SerialNumber1  (0x405)
        assert 1030 in RCM_IDS  # RAC_SerialNumber2  (0x406)

    def test_cdcm_ids(self):
        assert 1032 in CDCM_IDS  # CDCM_Status   (0x408)
        assert 1033 in CDCM_IDS  # CDCM_Error    (0x409)
        assert 1035 in CDCM_IDS  # CDCM_ACStatus (0x40B)

    def test_warning_signals_from_dbc(self):
        """find_warning_signals should discover key warning signals from DBC."""
        db = load_dbc()
        wmap = find_warning_signals(db)

        # Previously hardcoded frames must still be found.
        assert 612 in wmap  # PCU_Information_1  (0x264)
        assert "ABSWarningIndication" in wmap[612]
        assert "BrakeWarningIndication" in wmap[612]
        assert 772 in wmap  # BMS_System_Data_3
        assert 773 in wmap  # BMS_System_Data_4

        # The "General error active" signal must now be included.
        assert 770 in wmap  # BMS_System_Data_1 (0x302)
        assert "sys_errGeneral" in wmap[770]

    def test_is_warning_active(self):
        """is_warning_active should detect non-normal states."""
        assert is_warning_active("General error active") is True
        assert is_warning_active("Light On") is True
        assert is_warning_active(1) is True
        assert is_warning_active("Light Off") is False
        assert is_warning_active("No error") is False
        assert is_warning_active(0) is False
        assert is_warning_active("Fault not present") is False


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
        async with app.run_test(size=(120, 60)) as pilot:
            # Start with Live Data.
            await pilot.click("#btn-live")
            await pilot.pause()

            # Cycle through every other button.
            for btn_id in (
                "#btn-status", "#btn-errors", "#btn-warn",
                "#btn-bms", "#btn-pcu", "#btn-charge", "#btn-perf",
                "#btn-pas", "#btn-abs", "#btn-tpms",
                "#btn-rcm", "#btn-cdcm", "#btn-conn",
            ):
                await pilot.click(btn_id)
                await pilot.pause()

                # Content area should have children (not be empty).
                content = app.query_one("#content")
                assert len(content.children) > 0, (
                    f"Content area empty after clicking {btn_id}"
                )


class TestWarningsView:
    """Tests for the dynamically-populated Warnings view."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_warnings_view_renders_table(self):
        """Clicking Warnings should mount a DataTable with rows."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#btn-warn")
            await pilot.pause()

            table = app.query_one("#data-table", DataTable)
            assert table.row_count > 0

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_warnings_view_includes_sys_errGeneral(self):
        """The warnings table should show sys_errGeneral from the DBC."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#btn-warn")
            await pilot.pause()

            # sys_errGeneral (frame 770) must be in the warning map.
            assert 770 in app._warning_map
            assert "sys_errGeneral" in app._warning_map[770]

    def test_find_warning_signals_covers_more_than_old_hardcoded(self):
        """Dynamic scan should find more warning signals than the old 4-frame set."""
        db = load_dbc()
        wmap = find_warning_signals(db)

        # Old hardcoded set only covered frames 612, 771, 772, 773.
        # Dynamic scan should find additional frames.
        old_frames = {612, 771, 772, 773}
        new_frames = set(wmap.keys()) - old_frames
        assert len(new_frames) > 0, (
            "Dynamic scan should discover warning signals beyond the old hardcoded set"
        )
