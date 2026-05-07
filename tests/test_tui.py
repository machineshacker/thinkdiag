"""Tests for the TUI module."""

import time
from collections import deque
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
    PERFORMANCE_GAUGE_CONFIG,
    PERFORMANCE_IDS,
    PCU_IDS,
    POWER_RESERVE_MAX_AMPS,
    POWER_STEERING_IDS,
    RCM_IDS,
    TPMS_IDS,
    ThinkDiagApp,
)


def _strip_markup(s: str) -> str:
    """Drop Rich markup tags so visible content can be asserted."""
    import re
    return re.sub(r"\[/?[^\]]*\]", "", s)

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
        async with app.run_test(size=(120, 70)) as pilot:
            # Start with Live Data.
            await pilot.click("#btn-live")
            await pilot.pause()

            # Cycle through every other button.
            for btn_id in (
                "#btn-status", "#btn-errors",
                "#btn-bms-status",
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


class TestChargeDischargeGraph:
    """Tests for the graph helpers in the Charge/Discharge view."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_build_graphable_signals_returns_numeric_only(self):
        """Enums and 1-bit booleans should be excluded from graphable list."""
        from think_diag.tui import CHARGE_DISCHARGE_GRAPH_IDS
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()

        graphable = app._build_graphable_signals(CHARGE_DISCHARGE_GRAPH_IDS)

        assert len(graphable) > 0, "Expected at least some numeric signals"
        # Every entry must be a real signal in CHARGE_DISCHARGE_IDS.
        for fid, sig_name, _unit in graphable:
            assert fid in CHARGE_DISCHARGE_IDS
            msg = app.db.get_message_by_frame_id(fid)
            sig = msg.get_signal_by_name(sig_name)
            assert not sig.choices, f"{sig_name} is an enum and shouldn't be graphable"
            assert sig.length > 1, f"{sig_name} is single-bit and shouldn't be graphable"

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_record_history_appends_numeric_signals(self):
        """_record_history should add a (timestamp, value) entry per graphable signal."""
        from think_diag.tui import CHARGE_DISCHARGE_GRAPH_IDS
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()

        # Synthetic snapshot covering one charge/discharge frame.
        snapshot = {
            769: ("BMS_System_Data_0", {
                "Battery_Voltage": 105.4,
                "Battery_Current": -22.1,
                "some_enum": "Charging",   # str — should be skipped
                "is_active": True,         # bool — should be skipped
            }),
            999: ("Other_Frame", {"Voltage": 1.0}),  # not in CHARGE_DISCHARGE_IDS
        }

        app._record_history(snapshot, CHARGE_DISCHARGE_GRAPH_IDS)

        assert "769:Battery_Voltage" in app._graph_history
        assert "769:Battery_Current" in app._graph_history
        assert "769:some_enum" not in app._graph_history
        assert "769:is_active" not in app._graph_history
        assert "999:Voltage" not in app._graph_history

        v = app._graph_history["769:Battery_Voltage"]
        assert len(v) == 1
        ts, val = v[0]
        assert val == 105.4
        assert ts > 0

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_record_history_throttles_duplicates(self):
        """Two rapid calls should produce only one history entry."""
        from think_diag.tui import CHARGE_DISCHARGE_GRAPH_IDS
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()

        snapshot = {769: ("BMS_System_Data_0", {"Battery_Voltage": 105.4})}
        app._record_history(snapshot, CHARGE_DISCHARGE_GRAPH_IDS)
        app._record_history(snapshot, CHARGE_DISCHARGE_GRAPH_IDS)

        v = app._graph_history["769:Battery_Voltage"]
        assert len(v) == 1, "Throttle should suppress samples within 0.25 s"

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_render_chart_no_signals_selected(self):
        """With no signals selected, the chart shows a placeholder hint."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()
        out = app._render_chart([], set(), 60.0)
        assert "No signals selected" in out

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    def test_render_chart_with_history(self):
        """A signal with history should render a plotted line and current value."""
        from think_diag.tui import CHARGE_DISCHARGE_GRAPH_IDS
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        app.db = load_dbc()
        graphable = app._build_graphable_signals(CHARGE_DISCHARGE_GRAPH_IDS)

        # Synthetic ramp 0..19 spread evenly across the 60 s window.
        now = app._trc_messages[-1].time_ms / 1000.0 if app._trc_messages else 1000.0
        history = deque()
        for i in range(20):
            t = now - 60.0 + i * 3.0
            history.append((t, float(i)))
        app._graph_history["769:Battery_Voltage"] = history

        out = app._render_chart(graphable, {"769:Battery_Voltage"}, 60.0)

        # Legend should show both message and signal names.
        assert "Battery_Voltage" in out
        assert "BMS_System_Data_0" in out
        # Plot must contain the line marker character.
        assert "●" in out
        # Frame characters should be present.
        assert "╭" in out and "╯" in out
        # Current value should be shown (final ramp sample = 19.0).
        assert "19.00" in out
        # Time axis labels.
        assert "now" in out
        assert "-1m" in out  # -window label for 60 s
        # Y axis: tick marker, top (max) and bottom (min) values, primary marker.
        assert "┤" in out
        assert "0.00" in out  # bottom-tick value (vmin = 0)
        assert "◀ Y" in out

    def test_format_window(self):
        app = ThinkDiagApp()
        assert app._format_window(30) == "30s"
        assert app._format_window(60) == "1m"
        assert app._format_window(300) == "5m"
        assert app._format_window(3600) == "1h"
        # Backward-compat: no arg uses the instance's _graph_window_s.
        app._graph_window_s = 1800
        assert app._format_window() == "30m"


class TestChargeDischargeView:
    """Integration tests for the Charge/Discharge view in the running app."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_charge_discharge_starts_in_table_mode(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-charge")
            await pilot.pause()

            # Default: table view with a graph-toggle button.
            app.query_one("#data-table", DataTable)
            app.query_one("#cg-toggle", Button)
            assert app._graph_mode is False

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_charge_discharge_toggle_to_graph(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-charge")
            await pilot.pause()
            await pilot.click("#cg-toggle")
            await pilot.pause()

            # Graph view: chart + window buttons present, no data table.
            assert app._graph_mode is True
            app.query_one("#cg-chart", Static)
            app.query_one("#cg-win-60", Button)
            with pytest.raises(Exception):
                app.query_one("#data-table", DataTable)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_charge_discharge_window_button_updates_state(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-charge")
            await pilot.pause()
            await pilot.click("#cg-toggle")
            await pilot.pause()

            await pilot.click("#cg-win-300")
            await pilot.pause()

            assert app._graph_window_s == 300.0
            btn_300 = app.query_one("#cg-win-300", Button)
            btn_60 = app.query_one("#cg-win-60", Button)
            assert btn_300.has_class("-on")
            assert not btn_60.has_class("-on")


class TestPerformanceGaugeConfig:
    """The gauge config drives every gauge in the Performance view."""

    def test_config_covers_required_signals(self):
        """All six signals from the spec must each have a gauge entry."""
        required = {
            (769, "sys_voltage"),
            (769, "sys_current"),
            (611, "SLI_AmbientTemperature"),
            (769, "sys_tempMean"),
            (769, "sys_dod"),
            (611, "VehicleSpeed"),
        }
        present = {(c["frame_id"], c["signal"]) for c in PERFORMANCE_GAUGE_CONFIG}
        assert required.issubset(present)
        assert len(PERFORMANCE_GAUGE_CONFIG) == 6

    def test_voltage_range(self):
        cfg = next(c for c in PERFORMANCE_GAUGE_CONFIG if c["signal"] == "sys_voltage")
        assert cfg["vmin"] == 240.0
        assert cfg["vmax"] == 405.0
        assert cfg["unit"] == "V"

    def test_current_is_power_reserve(self):
        cfg = next(c for c in PERFORMANCE_GAUGE_CONFIG if c["signal"] == "sys_current")
        assert cfg.get("kind") == "reserve"
        assert cfg["vmin"] == 0.0
        assert cfg["vmax"] == 100.0
        assert cfg["unit"] == "%"
        assert POWER_RESERVE_MAX_AMPS == 73.5

    def test_temperature_ranges(self):
        for sig in ("SLI_AmbientTemperature", "sys_tempMean"):
            cfg = next(c for c in PERFORMANCE_GAUGE_CONFIG if c["signal"] == sig)
            assert cfg["vmin"] == -10.0
            assert cfg["vmax"] == 50.0

    def test_dod_is_reversed(self):
        """sys_dod gauge labels go 100 (left) → 0 (right) per spec."""
        cfg = next(c for c in PERFORMANCE_GAUGE_CONFIG if c["signal"] == "sys_dod")
        assert cfg["vmin"] == 100.0
        assert cfg["vmax"] == 0.0

    def test_speed_range(self):
        cfg = next(c for c in PERFORMANCE_GAUGE_CONFIG if c["signal"] == "VehicleSpeed")
        assert cfg["vmin"] == 0.0
        assert cfg["vmax"] == 140.0
        assert cfg["unit"] == "kph"


class TestRenderGauge:
    """Pixel-level checks on the half-circle gauge renderer."""

    def test_returns_consistent_visible_width(self):
        """All lines of one gauge have the same visible width — required for tiling."""
        app = ThinkDiagApp()
        lines = app._render_gauge("PACK VOLTAGE", 320.0, 240.0, 405.0, "V")
        widths = {len(_strip_markup(line)) for line in lines}
        assert widths == {app._GAUGE_W}

    def test_includes_endpoint_labels_and_pivot(self):
        """Endpoint labels appear inside the rendered gauge, plus the pivot dot."""
        app = ThinkDiagApp()
        out = "\n".join(
            _strip_markup(line)
            for line in app._render_gauge("X", 50.0, 0.0, 100.0, "%")
        )
        assert "0" in out
        assert "100" in out
        assert "●" in out  # pivot
        assert "▪" in out  # at least one needle cell
        assert "50.00 %" in out

    def test_no_value_renders_open_pivot_no_needle(self):
        """With value=None the gauge has the open pivot and no needle marks."""
        app = ThinkDiagApp()
        out = "\n".join(
            _strip_markup(line)
            for line in app._render_gauge("X", None, 0.0, 100.0, "%")
        )
        assert "○" in out  # open pivot
        assert "▪" not in out  # no needle squares
        assert "--" in out

    def test_clamps_out_of_range_values(self):
        """Values past vmax don't crash and don't escape the card."""
        app = ThinkDiagApp()
        for v in (-9999.0, 9999.0):
            lines = app._render_gauge("X", v, 0.0, 100.0, "%")
            widths = {len(_strip_markup(line)) for line in lines}
            assert widths == {app._GAUGE_W}

    def test_reversed_range_places_high_value_on_left(self):
        """vmin > vmax (e.g. DOD) reverses tick label order — 100 left, 0 right."""
        app = ThinkDiagApp()
        lines = [
            _strip_markup(line)
            for line in app._render_gauge("DOD", 50.0, 100.0, 0.0, "%")
        ]
        # Find the pivot row — that's where leftmost / rightmost end labels live.
        pivot_row = next(line for line in lines if "●" in line)
        # "100" is on the left half, "0" appears in the right half.
        idx_100 = pivot_row.find("100")
        idx_0 = pivot_row.rfind("0")
        assert 0 <= idx_100 < len(pivot_row) // 2
        assert idx_0 > len(pivot_row) // 2


class TestRenderPerformanceGauges:
    """The grid renderer that tiles 6 gauges from a snapshot."""

    def test_grid_renders_all_six_labels(self):
        app = ThinkDiagApp()
        snapshot = {
            769: ("BMS_System_Data_0", {
                "sys_voltage": 312.0,
                "sys_current": 24.2,
                "sys_tempMean": 28.0,
                "sys_dod": 35.0,
            }),
            611: ("PCU_Information_0", {
                "SLI_AmbientTemperature": 18.5,
                "VehicleSpeed": 65.0,
            }),
        }
        out = _strip_markup(app._render_performance_gauges(snapshot))
        for label in (
            "PACK VOLTAGE", "POWER RESERVE", "AMBIENT TEMP",
            "PACK TEMP", "DEPTH OF DISCHARGE", "VEHICLE SPEED",
        ):
            assert label in out, f"missing gauge {label!r}"

    def test_power_reserve_inverts_current(self):
        """0 A drawn → 100% reserve; full discharge → 0% reserve."""
        app = ThinkDiagApp()
        zero = _strip_markup(app._render_performance_gauges({
            769: ("BMS_System_Data_0", {"sys_current": 0.0}),
        }))
        full = _strip_markup(app._render_performance_gauges({
            769: ("BMS_System_Data_0", {"sys_current": POWER_RESERVE_MAX_AMPS}),
        }))
        assert "100.00 %" in zero
        assert "0.00 %" in full
        # Raw amps shown as the secondary readout.
        assert f"{POWER_RESERVE_MAX_AMPS:.1f} A" in full

    def test_power_reserve_clamps_negative_current(self):
        """Regen/charging (negative current) clamps to 100% reserve."""
        app = ThinkDiagApp()
        out = _strip_markup(app._render_performance_gauges({
            769: ("BMS_System_Data_0", {"sys_current": -10.0}),
        }))
        assert "100.00 %" in out

    def test_missing_snapshot_renders_placeholder(self):
        """An empty snapshot still renders all six cards with `--` placeholders."""
        app = ThinkDiagApp()
        out = _strip_markup(app._render_performance_gauges({}))
        assert out.count("--") >= 6
        assert "PACK VOLTAGE" in out


class TestPerformanceView:
    """Integration tests for the Performance view in the running app."""

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_performance_starts_in_gauge_mode(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-perf")
            await pilot.pause()

            assert app._perf_view_mode == "gauges"
            app.query_one("#perf-gauges", Static)
            # All three mode buttons are present.
            app.query_one("#perf-mode-gauges", Button)
            app.query_one("#perf-mode-table", Button)
            app.query_one("#perf-mode-graph", Button)
            with pytest.raises(Exception):
                app.query_one("#data-table", DataTable)
            with pytest.raises(Exception):
                app.query_one("#perf-chart", Static)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_performance_switch_to_table(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-perf")
            await pilot.pause()
            await pilot.click("#perf-mode-table")
            await pilot.pause()

            assert app._perf_view_mode == "table"
            app.query_one("#data-table", DataTable)
            with pytest.raises(Exception):
                app.query_one("#perf-gauges", Static)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_performance_switch_to_graph(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-perf")
            await pilot.pause()
            await pilot.click("#perf-mode-graph")
            await pilot.pause()

            assert app._perf_view_mode == "graph"
            app.query_one("#perf-chart", Static)
            app.query_one("#perf-win-60", Button)
            # Default selection seeds two gauge signals.
            assert len(app._perf_graph_signals) >= 1
            with pytest.raises(Exception):
                app.query_one("#perf-gauges", Static)
            with pytest.raises(Exception):
                app.query_one("#data-table", DataTable)

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_performance_graph_window_button_updates_state(self):
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-perf")
            await pilot.pause()
            await pilot.click("#perf-mode-graph")
            await pilot.pause()

            await pilot.click("#perf-win-300")
            await pilot.pause()

            assert app._perf_graph_window_s == 300.0
            btn_300 = app.query_one("#perf-win-300", Button)
            btn_60 = app.query_one("#perf-win-60", Button)
            assert btn_300.has_class("-on")
            assert not btn_60.has_class("-on")

    @pytest.mark.skipif(not SAMPLE_TRC.exists(), reason="sample .trc not found")
    @pytest.mark.asyncio
    async def test_performance_graph_signal_toggle(self):
        """Clicking a signal button flips it in/out of _perf_graph_signals."""
        app = ThinkDiagApp(trc_path=str(SAMPLE_TRC))
        async with app.run_test(size=(160, 60)) as pilot:
            await pilot.click("#btn-perf")
            await pilot.pause()
            await pilot.click("#perf-mode-graph")
            await pilot.pause()

            # Find a signal that started OFF (the default seeds only voltage
            # and current), then click it once to confirm it becomes selected.
            off_idx = next(
                idx
                for idx, (fid, sig, _) in enumerate(app._perf_graphable)
                if f"{fid}:{sig}" not in app._perf_graph_signals
            )
            fid, sig, _ = app._perf_graphable[off_idx]
            key = f"{fid}:{sig}"

            await pilot.click(f"#perf-sig-{off_idx}")
            await pilot.pause()
            assert key in app._perf_graph_signals
            assert app.query_one(f"#perf-sig-{off_idx}", Button).has_class("-on")

    def test_build_perf_graphable_returns_gauge_signals(self):
        """_build_perf_graphable yields one entry per gauge config item."""
        from think_diag.tui import PERFORMANCE_GAUGE_CONFIG
        app = ThinkDiagApp()
        app.db = load_dbc()
        graphable = app._build_perf_graphable()
        assert len(graphable) == len(PERFORMANCE_GAUGE_CONFIG)
        keys = {(fid, sig) for fid, sig, _ in graphable}
        for cfg in PERFORMANCE_GAUGE_CONFIG:
            assert (cfg["frame_id"], cfg["signal"]) in keys
