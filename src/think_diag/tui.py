"""Textual TUI for Think-Diag."""

from __future__ import annotations

import math
import re
import time
from collections import deque
from pathlib import Path
from threading import Lock

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, RichLog, Static
from textual.worker import get_current_worker
from textual import work

from think_diag.bms_codes import (
    EDL_DATA00_ID,
    decode_contactor_code,
    decode_err_reason,
    needs_bms_reset,
)
from datetime import datetime as _dt

from think_diag.can import (
    BMS_RESET_ACK_DATA,
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    TrcMessage,
    TrcWriter,
    open_bus,
    decode_message,
    find_canable_devices,
    find_fault_signals,
    find_warning_signals,
    is_signal_faulted,
    is_warning_active,
    load_dbc,
    parse_trc_file,
    send_can_frame,
)
from think_diag.commands._common import format_value, THINK_LOGO


# CAN frame IDs (decimal) for each filtered view.
# Hex equivalents noted in comments for cross-reference with DBC.

BMS_EDL_IDS: set[int] = {
    # BMS_StartUp(0x300) .. BMS_SystemData_9(0x30A)
    768, 769, 770, 771, 772, 773, 774, 775, 776, 777, 778,
    # BMS_SerialNumber 1 & 2 (0x30E, 0x30F)
    782, 783,
    # EDL_Data00 (0x610), EDL_Data01 (0x611)
    1552, 1553,
    # BMS_Diagnostic_Faults 1-3 (0x721-0x723)
    1825, 1826, 1827,
}

PCU_IDS: set[int] = {
    514,  # PCU_Torque          (0x202) — motor torque/speed, accelerator, fault
    593,  # PCU_Immo            (0x251) — vehicle status, immobilizer
    611,  # PCU_Information_0   (0x263) — vehicle speed, SLI voltage, temps
    612,  # PCU_Information_1   (0x264) — indicators, gear position, pilot signal
    613,  # PCU_Information_2   (0x265) — econometer, speed, DOD indication
    784,  # PCU_Master_Command  (0x310) — mode requests, charger/TIM/DC-DC status
    785,  # PCU_Vehicle_Charge  (0x311) — charge requests, available mains current
    849,  # PCU_LogInResponse   (0x351) — charger request, assigned ID
    850,  # PCU_ChargerCmd      (0x352) — charger enable, power demand, voltage limit
}

CHARGE_DISCHARGE_IDS: set[int] = {
    769,  # BMS_System_Data_0 (0x301) — voltage, current, temp, DOD
    770,  # BMS_System_Data_1 (0x302) — max discharge current, min voltage
    774,  # BMS_System_Data_5 (0x306) — energy content, internal resistance
    850,  # PCU_ChargerCmd    (0x352) — charger enable, power demand, voltage limit
    851,  # CHG_Status1       (0x353) — charger status, mains/DC current, DC voltage
    852,  # CHG_Status2       (0x354) — charger temps, mains voltage, available power
    853,  # CHG_Errors        (0x355) — charger error signals
}

# Subset of CHARGE_DISCHARGE_IDS that we actually plot. 0x306 (energy content,
# internal resistance) is shown in the table but isn't useful as a time-series.
CHARGE_DISCHARGE_GRAPH_IDS: set[int] = CHARGE_DISCHARGE_IDS - {774}

PERFORMANCE_IDS: set[int] = {
    769,  # BMS_System_Data_0 (0x301) — current, voltage, mean temp
    770,  # BMS_System_Data_1 (0x302) — max discharge current
    611,  # PCU_Information_0 (0x263) — vehicle speed, SLI voltage, temps
}

# Frames the Performance graph records and plots. Only frames carrying the
# six gauge metrics are needed; 0x302 has no gauge signal.
PERFORMANCE_GRAPH_IDS: set[int] = {
    769,  # BMS_System_Data_0 — sys_voltage, sys_current, sys_tempMean, sys_dod
    611,  # PCU_Information_0 — SLI_AmbientTemperature, VehicleSpeed
}

# Power reserve gauge: 100% reserve at 0 A drawn, 0% at this many amps drawn.
POWER_RESERVE_MAX_AMPS: float = 73.5

# Performance dashboard gauges. Each entry drives one analog-style gauge.
# kind="reserve" computes a 0–100% reserve from sys_current via
# POWER_RESERVE_MAX_AMPS; kind="invert" maps a 0–100 input to a
# 100→0 sweep (DOD shown as State of Charge style).
PERFORMANCE_GAUGE_CONFIG: list[dict] = [
    {
        "label": "PACK VOLTAGE",
        "frame_id": 769,
        "signal": "sys_voltage",
        "vmin": 240.0,
        "vmax": 405.0,
        "unit": "V",
    },
    {
        "label": "POWER RESERVE",
        "frame_id": 769,
        "signal": "sys_current",
        "vmin": 0.0,
        "vmax": 100.0,
        "unit": "%",
        "kind": "reserve",
        "raw_unit": "A",
    },
    {
        "label": "AMBIENT TEMP",
        "frame_id": 611,
        "signal": "SLI_AmbientTemperature",
        "vmin": -10.0,
        "vmax": 50.0,
        "unit": "°C",
    },
    {
        "label": "PACK TEMP",
        "frame_id": 769,
        "signal": "sys_tempMean",
        "vmin": -10.0,
        "vmax": 50.0,
        "unit": "°C",
    },
    {
        "label": "DEPTH OF DISCHARGE",
        "frame_id": 769,
        "signal": "sys_dod",
        "vmin": 100.0,
        "vmax": 0.0,
        "unit": "%",
    },
    {
        "label": "VEHICLE SPEED",
        "frame_id": 611,
        "signal": "VehicleSpeed",
        "vmin": 0.0,
        "vmax": 140.0,
        "unit": "kph",
    },
]

CAR_STATUS_IDS: set[int] = {
    1088,  # VCU_Status        (0x440) — SW version, TPMS button, PTC ready
    1120,  # RCM_Status        (0x460) — RIL request
    1173,  # PAS_Status        (0x495) — power-assisted steering status
    1200,  # ABS_Brake_2       (0x4B0) — wheel speeds
    851,   # CHG_Status1       (0x353) — charger status, currents, voltage
    769,   # BMS_System_Data_0 (0x301) — current, voltage, DOD, mean temp
}

POWER_STEERING_IDS: set[int] = {
    277,  # PAS_Version (0x115) — PAS version, supplier, calibration
}

ABS_IDS: set[int] = {
    528,  # ABS_Brake_1 (0x210) — wheel speed sensing, EBD/ABS status
}

TPMS_IDS: set[int] = {
    836,  # TPMS_Wheel_Pressure  (0x344) — tyre pressures
    837,  # TPMS_Status_and_HMI  (0x345) — warnings, learn status
    838,  # TPMS_Debug           (0x346) — debug data
}

RCM_IDS: set[int] = {
    35,    # RCM_Event          (0x023) — event notification, fuel cut-off
    1025,  # RAC_Status         (0x401) — airbag, GPS, GSM, crash event
    1026,  # RAC_CarShareStatus (0x402) — car sharing state
    1027,  # RAC_Time           (0x403) — time/date
    1028,  # RAC_Information    (0x404) — odometer, supply voltage
    1029,  # RAC_SerialNumber1  (0x405) — serial number part 1
    1030,  # RAC_SerialNumber2  (0x406) — serial number part 2
}

CDCM_IDS: set[int] = {
    69,    # CDCM_PTC      (0x045) — PTC heater power, status, fan speed
    1032,  # CDCM_Status   (0x408) — operation state, outputs, temps
    1033,  # CDCM_Error    (0x409) — OC/SC faults, sensor errors
    1035,  # CDCM_ACStatus (0x40B) — AC system, inverter, heater
}


class ThinkDiagApp(App):
    """Think-Diag Terminal User Interface."""

    TITLE = "Think-Diag"
    SUB_TITLE = "Ford Think City Diagnostics"

    CSS = """
    Screen {
        background: #0a0a14;
    }

    /* ── frame structure ──────────────────────────────── */

    #td-header {
        dock: top;
        height: 2;
    }

    #td-bar-top {
        height: 1;
        background: #3b4354;
    }

    #td-elbow-top {
        height: 1;
    }

    #td-cap-top {
        width: 27;
        height: 1;
        background: #3b4354;
    }

    #td-title {
        width: 1fr;
        height: 1;
        color: #cc8855;
        text-style: bold;
        text-align: right;
        padding: 0 2;
        content-align: right middle;
    }

    #td-footer {
        dock: bottom;
        height: 2;
    }

    #td-elbow-bottom {
        height: 1;
    }

    #td-cap-bottom {
        width: 27;
        height: 1;
        background: #3b4354;
    }

    #td-status {
        width: 1fr;
        height: 1;
        color: #8899aa;
        padding: 0 2;
        content-align: right middle;
    }

    #td-bar-bottom {
        height: 1;
        background: #3b4354;
    }

    /* ── Sidebar & connecting strip ──────────────────── */

    #sidebar {
        width: 26;
        background: #0a0a14;
        padding: 1 0 0 0;
        overflow-y: auto;
    }

    #td-strip {
        width: 1;
        background: #3b4354;
    }

    .td-gap {
        height: 1;
    }

    /* ── Base button styling ────────────────────────────── */

    #sidebar Button {
        width: 100%;
        height: 3;
        margin: 0 0 1 0;
        border: none;
        text-style: bold;
        content-align: center middle;
        padding: 0 1;
    }

    #sidebar Button:hover {
        border: none;
    }

    #sidebar Button:focus {
        border: none;
        text-style: bold underline;
    }

    #sidebar Button.-active {
        border: none;
        tint: transparent;
    }

    /* ── button color groups ─────────────────────────── */

    /* Amber — BMS status (fault check) */
    #btn-bms-status {
        background: #bb6622;
        color: #1a1c24;
    }
    #btn-bms-status:hover {
        background: #dd8833;
        color: #1a1c24;
    }

    /* Dark slate */
    #btn-conn, #btn-bms, #btn-perf, #btn-abs, #btn-cdcm {
        background: #3b4354;
        color: #8899aa;
    }
    #btn-conn:hover, #btn-bms:hover, #btn-perf:hover,
    #btn-abs:hover, #btn-cdcm:hover {
        background: #4e5d73;
        color: #ccddef;
    }

    /* Blue-gray */
    #btn-pcu, #btn-charge {
        background: #475466;
        color: #aabbcc;
    }
    #btn-pcu:hover, #btn-charge:hover {
        background: #576678;
        color: #ccddef;
    }

    /* Lavender */
    #btn-live {
        background: #9b99b5;
        color: #1a1c24;
    }
    #btn-live:hover {
        background: #aeacc7;
        color: #1a1c24;
    }

    /* Cyan */
    #btn-status {
        background: #5bb4e5;
        color: #1a1c24;
    }
    #btn-status:hover {
        background: #7bc5ef;
        color: #1a1c24;
    }

    /* Red */
    #btn-errors, #btn-pas {
        background: #ee4422;
        color: #1a1c24;
    }
    #btn-errors:hover, #btn-pas:hover {
        background: #ff6644;
        color: #1a1c24;
    }

    /* Dark red */
    #btn-tpms {
        background: #993333;
        color: #ddbbbb;
    }
    #btn-tpms:hover {
        background: #aa4444;
        color: #ffdddd;
    }

    /* Maroon */
    #btn-rcm {
        background: #773333;
        color: #ddbbbb;
    }
    #btn-rcm:hover {
        background: #884444;
        color: #ffdddd;
    }

    /* ── Content area ────────────────────────────────── */

    #content {
        padding: 1 2;
        background: #0a0a14;
    }

    .view-title {
        text-style: bold;
        color: #cc8855;
        margin-bottom: 1;
    }

    #live-log {
        height: 1fr;
        background: #0a0a14;
    }

    #data-table {
        height: 1fr;
    }

    DataTable > .datatable--header {
        background: #3b4354;
        color: #cc8855;
        text-style: bold;
    }

    DataTable > .datatable--cursor {
        background: #475466;
        color: #ccddef;
    }

    DataTable > .datatable--hover {
        background: #2a3040;
    }

    #bms-reset-banner {
        background: #cc2222;
        color: #ffffff;
        text-style: bold;
        text-align: center;
        padding: 1 2;
        margin-bottom: 0;
        display: none;
    }

    #bms-reset-banner.visible {
        display: block;
    }

    #btn-bms-reset {
        width: 100%;
        height: 3;
        margin: 0 0 1 0;
        background: #cc2222;
        color: #ffffff;
        text-style: bold;
        border: none;
        content-align: center middle;
        display: none;
    }

    #btn-bms-reset.visible {
        display: block;
    }

    #btn-bms-reset:hover {
        background: #ee4422;
        border: none;
    }

    #btn-bms-reset.success {
        background: #228833;
        display: block;
    }

    #btn-bms-reset.success:hover {
        background: #33aa44;
    }

    #welcome {
        color: #cc8855;
    }

    /* ── Charge/Discharge graph controls ─────────────────── */

    #cg-toggle {
        width: auto;
        min-width: 18;
        height: 1;
        margin: 0 0 1 0;
        padding: 0 2;
        border: none;
        background: #475466;
        color: #aabbcc;
        text-style: bold;
    }
    #cg-toggle:hover {
        background: #576678;
        color: #ccddef;
        border: none;
    }
    #cg-toggle:focus {
        border: none;
        text-style: bold underline;
    }

    .cg-row {
        height: 1;
        margin-bottom: 1;
    }

    .cg-row-label {
        width: 16;
        height: 1;
        color: #cc8855;
        content-align: left middle;
    }

    .cg-btn {
        width: auto;
        min-width: 6;
        height: 1;
        margin: 0 1 0 0;
        padding: 0 1;
        border: none;
        background: #3b4354;
        color: #aabbcc;
    }
    .cg-btn:hover {
        background: #4e5d73;
        color: #ccddef;
        border: none;
    }
    .cg-btn:focus {
        border: none;
        text-style: bold underline;
    }
    .cg-btn.-on {
        background: #5bb4e5;
        color: #1a1c24;
    }
    .cg-btn.-on:hover {
        background: #7bc5ef;
        color: #1a1c24;
    }

    #cg-signals {
        height: auto;
        max-height: 8;
        overflow-y: auto;
        margin-bottom: 1;
    }

    #cg-chart {
        height: 1fr;
        background: #0a0a14;
        color: #ccddef;
        padding: 1 0;
    }

    /* ── Performance view (gauges / table / graph) ──────────────── */

    .perf-row {
        height: 1;
        margin-bottom: 1;
    }

    .perf-row-label {
        width: 16;
        height: 1;
        color: #cc8855;
        content-align: left middle;
    }

    .perf-mode-btn {
        width: auto;
        min-width: 10;
        height: 1;
        margin: 0 1 0 0;
        padding: 0 2;
        border: none;
        background: #475466;
        color: #aabbcc;
        text-style: bold;
    }
    .perf-mode-btn:hover {
        background: #576678;
        color: #ccddef;
        border: none;
    }
    .perf-mode-btn:focus {
        border: none;
        text-style: bold underline;
    }
    .perf-mode-btn.-on {
        background: #5bb4e5;
        color: #1a1c24;
    }
    .perf-mode-btn.-on:hover {
        background: #7bc5ef;
        color: #1a1c24;
    }

    .perf-btn {
        width: auto;
        min-width: 6;
        height: 1;
        margin: 0 1 0 0;
        padding: 0 1;
        border: none;
        background: #3b4354;
        color: #aabbcc;
    }
    .perf-btn:hover {
        background: #4e5d73;
        color: #ccddef;
        border: none;
    }
    .perf-btn:focus {
        border: none;
        text-style: bold underline;
    }
    .perf-btn.-on {
        background: #5bb4e5;
        color: #1a1c24;
    }
    .perf-btn.-on:hover {
        background: #7bc5ef;
        color: #1a1c24;
    }

    #perf-signals {
        height: auto;
        max-height: 8;
        overflow-y: auto;
        margin-bottom: 1;
    }

    #perf-gauges {
        height: 1fr;
        background: #0a0a14;
        color: #ccddef;
        padding: 1 0;
    }

    #perf-chart {
        height: 1fr;
        background: #0a0a14;
        color: #ccddef;
        padding: 1 0;
    }
    """

    BINDINGS = [
        ("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        dbc_path: str | None = None,
        trc_path: str | None = None,
        tty_baudrate: int = 2_000_000,
    ):
        super().__init__()
        self.dbc_path = dbc_path
        self.trc_path = trc_path
        self.tty_baudrate = tty_baudrate
        self.db = None
        self.bus = None
        self._lock = Lock()
        # frame_id -> (message_name, {signal_name: value})
        self.latest_values: dict[int, tuple[str, dict[str, object]]] = {}
        self._fault_map: dict[int, list[str]] = {}
        self._warning_map: dict[int, list[str]] = {}
        self._active_view: str | None = None
        self._view_filter: set[int] | None = None
        self._refresh_timer = None
        self._dashboard_row_keys: set[str] = set()
        self._col_value_key = None  # ColumnKey for "Value" in dashboard table
        self._bms_status_col_status = None  # ColumnKey for BMS status view
        self._bms_status_col_desc = None    # ColumnKey for BMS status view
        self._bms_reset_pending = False     # True after sending 0x61E, waiting for 0x61F
        # Trace-file mode: parsed messages kept for the live-replay view.
        self._trc_messages: list[TrcMessage] = []
        self._trc_mode: bool = trc_path is not None
        # Live recording: TrcWriter when active, None when idle.
        self._trc_writer: TrcWriter | None = None
        self._trc_writer_path: Path | None = None
        # Charge / Discharge graph state.
        self._graph_mode: bool = False
        self._graph_window_s: float = 60.0
        self._graph_history: dict[str, deque[tuple[float, float]]] = {}
        self._graph_signals: set[str] = set()
        # Stable order: button "cg-sig-{idx}" maps to _graphable[idx].
        self._graphable: list[tuple[int, str, str]] = []
        # Performance view: "gauges" (default), "table", or "graph".
        self._perf_view_mode: str = "gauges"
        # Per-view graph state — mirrors charge/discharge but scoped to the
        # six performance gauge signals so user selections don't bleed
        # between views.
        self._perf_graph_signals: set[str] = set()
        self._perf_graph_window_s: float = 60.0
        self._perf_graphable: list[tuple[int, str, str]] = []

    def compose(self) -> ComposeResult:
        # Top frame: full-width bar + elbow connecting to sidebar
        with Vertical(id="td-header"):
            yield Static("", id="td-bar-top")
            with Horizontal(id="td-elbow-top"):
                yield Static("", id="td-cap-top")
                yield Static(
                    "[#3b4354]\u2570\u2501\u2501[/]  "
                    "THINK-DIAG  \u2014  FORD THINK CITY DIAGNOSTICS",
                    id="td-title",
                )

        # Main area: sidebar | connecting strip | content
        with Horizontal(id="main"):
            with Vertical(id="sidebar"):
                yield Button("CONNECTIVITY", id="btn-conn")
                yield Button("LIVE DATA", id="btn-live")
                yield Button("CAR STATUS", id="btn-status")
                yield Button("ERRORS", id="btn-errors")
                yield Button("BMS STATUS", id="btn-bms-status")
                yield Static("", classes="td-gap")
                yield Button("BMS & EDL", id="btn-bms")
                yield Button("PCU DATA", id="btn-pcu")
                yield Button("POWER", id="btn-charge")
                yield Button("PERFORMANCE", id="btn-perf")
                yield Static("", classes="td-gap")
                yield Button("PAS", id="btn-pas")
                yield Button("ABS", id="btn-abs")
                yield Button("TPMS", id="btn-tpms")
                yield Button("RCM", id="btn-rcm")
                yield Button("CDCM", id="btn-cdcm")
            yield Static("", id="td-strip")
            with Vertical(id="content"):
                if self._trc_mode:
                    welcome = (
                        THINK_LOGO
                        + f"\n\nTrace file: [bold]{Path(self.trc_path).name}[/]"
                        + "\n\nSelect a view from the sidebar."
                    )
                else:
                    welcome = THINK_LOGO + "\n\nSelect a view from the sidebar."
                yield Static(welcome, id="welcome")

        # Bottom frame: elbow + full-width bar
        with Vertical(id="td-footer"):
            with Horizontal(id="td-elbow-bottom"):
                yield Static("", id="td-cap-bottom")
                yield Static(
                    "[#3b4354]\u256d\u2501\u2501[/]  [Q] QUIT",
                    id="td-status",
                )
            yield Static("", id="td-bar-bottom")

    def on_mount(self) -> None:
        self.db = load_dbc(self.dbc_path)
        self._fault_map = find_fault_signals(self.db)
        # Keep only active/present faults (drop stored, latched, history).
        for fid in list(self._fault_map):
            try:
                msg_name = self.db.get_message_by_frame_id(fid).name
            except KeyError:
                continue
            if any(kw in msg_name for kw in ("Stored", "Faults_2", "Faults_3")):
                del self._fault_map[fid]
                continue
            self._fault_map[fid] = [
                s
                for s in self._fault_map[fid]
                if not s.startswith(("History_Flt_", "Latched_Flt_", "VCUStored"))
            ]
            if not self._fault_map[fid]:
                del self._fault_map[fid]

        self._warning_map = find_warning_signals(self.db)

        # Pre-load trace file if provided.
        if self._trc_mode:
            self._trc_messages = parse_trc_file(self.trc_path)
            # Populate latest_values with the last decoded value per frame ID.
            for msg in self._trc_messages:
                result = decode_message(self.db, msg.can_id, msg.data)
                if result is not None:
                    name, decoded = result
                    self.latest_values[msg.can_id] = (name, decoded)
            # Default the graph window to the smallest preset that fits
            # the entire trace, so opening Charge/Discharge shows everything.
            if self._trc_messages:
                span = (
                    self._trc_messages[-1].time_ms
                    - self._trc_messages[0].time_ms
                ) / 1000.0
                presets = (30, 60, 300, 900, 1800, 3600, 10800, 21600)
                fit = next((p for p in presets if p >= span), presets[-1])
                self._graph_window_s = float(fit)
            try:
                title = self.query_one("#td-title", Static)
                title.update(
                    f"THINK-DIAG  \u2014  TRACE: {Path(self.trc_path).name}"
                    f"  ({len(self._trc_messages)} frames)"
                )
            except Exception:
                pass

    # ── helpers ───────────────────────────────────────────────────────────

    async def _clear_content(self) -> Vertical:
        """Remove all children from the content area and stop the refresh timer."""
        if self._refresh_timer is not None:
            self._refresh_timer.stop()
            self._refresh_timer = None
        content = self.query_one("#content", Vertical)
        await content.remove_children()
        return content

    def _ensure_bus(self) -> bool:
        """Connect to the CAN bus if not already connected."""
        if self.bus is not None:
            return True
        devices = find_canable_devices()
        if not devices:
            return False
        try:
            self.bus = open_bus(devices[0]["port"], tty_baudrate=self.tty_baudrate)
            return True
        except Exception:
            return False

    def _disconnect_bus(self) -> None:
        """Shut down the CAN bus and clear cached data."""
        if self.bus is not None:
            try:
                self.bus.shutdown()
            except Exception:
                pass
            self.bus = None
        self.latest_values.clear()

    @work(thread=True, exclusive=True, group="can")
    def _stop_can(self) -> None:
        """No-op worker — cancels any running CAN reader via exclusive group."""

    def _signal_unit(self, frame_id: int, signal_name: str) -> str:
        """Look up the engineering unit for a signal."""
        try:
            sig = self.db.get_message_by_frame_id(frame_id).get_signal_by_name(
                signal_name
            )
            return sig.unit if sig and sig.unit else ""
        except Exception:
            return ""

    # ── button dispatch ───────────────────────────────────────────────────

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        btn = event.button.id

        # The BMS reset button is handled without stopping the CAN reader,
        # because we need the background reader to catch the 0x61F ack.
        if btn == "btn-bms-reset":
            self._send_bms_reset()
            return

        # Recording toggle in the Live Data view — keeps the CAN reader
        # running so the recording starts/stops without dropping frames.
        if btn == "live-record":
            self._toggle_recording()
            return

        # Charge/Discharge sub-controls — keep the CAN reader running so
        # toggling graph mode or changing window/signals doesn't drop frames.
        if btn == "cg-toggle":
            self._graph_mode = not self._graph_mode
            await self._show_charge_discharge()
            return
        if btn and btn.startswith("cg-win-"):
            secs = int(btn.removeprefix("cg-win-"))
            self._graph_window_s = float(secs)
            for s in (30, 60, 300, 900, 1800, 3600, 10800, 21600):
                try:
                    b = self.query_one(f"#cg-win-{s}", Button)
                    if s == secs:
                        b.add_class("-on")
                    else:
                        b.remove_class("-on")
                except Exception:
                    pass
            self._refresh_charge_discharge()
            return
        if btn and btn.startswith("cg-sig-"):
            try:
                idx = int(btn.removeprefix("cg-sig-"))
            except ValueError:
                return
            if 0 <= idx < len(self._graphable):
                fid, sig_name, _ = self._graphable[idx]
                key = f"{fid}:{sig_name}"
                if key in self._graph_signals:
                    self._graph_signals.discard(key)
                    event.button.remove_class("-on")
                else:
                    self._graph_signals.add(key)
                    event.button.add_class("-on")
                self._refresh_charge_discharge()
            return

        # Performance view sub-controls — keep the CAN reader running so
        # changing modes/window/signals doesn't drop frames.
        if btn and btn.startswith("perf-mode-"):
            mode = btn.removeprefix("perf-mode-")
            if mode in ("gauges", "table", "graph"):
                self._perf_view_mode = mode
                await self._show_performance()
            return
        if btn and btn.startswith("perf-win-"):
            try:
                secs = int(btn.removeprefix("perf-win-"))
            except ValueError:
                return
            self._perf_graph_window_s = float(secs)
            for s in (30, 60, 300, 900, 1800, 3600, 10800, 21600):
                try:
                    b = self.query_one(f"#perf-win-{s}", Button)
                    if s == secs:
                        b.add_class("-on")
                    else:
                        b.remove_class("-on")
                except Exception:
                    pass
            self._refresh_performance()
            return
        if btn and btn.startswith("perf-sig-"):
            try:
                idx = int(btn.removeprefix("perf-sig-"))
            except ValueError:
                return
            if 0 <= idx < len(self._perf_graphable):
                fid, sig_name, _ = self._perf_graphable[idx]
                key = f"{fid}:{sig_name}"
                if key in self._perf_graph_signals:
                    self._perf_graph_signals.discard(key)
                    event.button.remove_class("-on")
                else:
                    self._perf_graph_signals.add(key)
                    event.button.add_class("-on")
                self._refresh_performance()
            return

        self._stop_can()

        if btn == "btn-conn":
            self._disconnect_bus()
            await self._show_connectivity()
        elif btn == "btn-live":
            await self._show_live()
        elif btn == "btn-errors":
            await self._show_table("errors", "Active Errors")
        elif btn == "btn-bms-status":
            await self._show_bms_status()
        elif btn == "btn-bms":
            await self._show_table("dashboard", "BMS & EDL Data", BMS_EDL_IDS)
        elif btn == "btn-pcu":
            await self._show_table("dashboard", "PCU Data", PCU_IDS)
        elif btn == "btn-charge":
            await self._show_charge_discharge()
        elif btn == "btn-perf":
            await self._show_performance()
        elif btn == "btn-status":
            await self._show_table("dashboard", "Car Status", CAR_STATUS_IDS)
        elif btn == "btn-pas":
            await self._show_table("dashboard", "PowerSteering", POWER_STEERING_IDS)
        elif btn == "btn-abs":
            await self._show_table("dashboard", "ABS", ABS_IDS)
        elif btn == "btn-tpms":
            await self._show_table("dashboard", "TPMS", TPMS_IDS)
        elif btn == "btn-rcm":
            await self._show_table("dashboard", "RCM", RCM_IDS)
        elif btn == "btn-cdcm":
            await self._show_table("dashboard", "CDCM", CDCM_IDS)

    # ── connectivity view ─────────────────────────────────────────────────

    async def _show_connectivity(self) -> None:
        self._active_view = "conn"
        content = await self._clear_content()

        if self._trc_mode:
            trc = Path(self.trc_path)
            unique_ids = {m.can_id for m in self._trc_messages}
            decoded_ids = set(self.latest_values.keys())
            lines = [
                "[bold green]Trace File Loaded[/]\n",
                f"  File:            {trc.name}",
                f"  Size:            {trc.stat().st_size / 1024:.1f} KB",
                f"  Total frames:    {len(self._trc_messages)}",
                f"  Unique CAN IDs:  {len(unique_ids)}",
                f"  Decoded IDs:     {len(decoded_ids)}",
            ]
            if self._trc_messages:
                span = self._trc_messages[-1].time_ms - self._trc_messages[0].time_ms
                lines.append(f"  Time span:       {span / 1000:.1f} s")
            text = "\n".join(lines)
            await content.mount(
                Static("[bold]Trace File Info[/]\n", classes="view-title")
            )
        else:
            devices = find_canable_devices()
            if devices:
                lines = ["[bold green]CANable Device Connected[/]\n"]
                for dev in devices:
                    lines.append(f"  Port:         {dev['port']}")
                    lines.append(f"  VID:PID:      {dev['vid']}:{dev['pid']}")
                    lines.append(f"  Manufacturer: {dev['manufacturer']}")
                    lines.append(f"  Product:      {dev['product']}")
                text = "\n".join(lines)
            else:
                text = (
                    "[bold red]No CANable devices found.[/]\n\n"
                    "Connect a CANable USB-CAN adapter and press the button again."
                )
            await content.mount(
                Static("[bold]Connectivity Test[/]\n", classes="view-title")
            )

        await content.mount(Static(text))

    # ── live streaming view ───────────────────────────────────────────────

    async def _show_live(self) -> None:
        self._active_view = "live"
        content = await self._clear_content()

        if self._trc_mode:
            title = f"Trace Replay — {Path(self.trc_path).name}"
            await content.mount(
                Static(f"[bold]{title}[/]\n", classes="view-title")
            )
            await content.mount(
                RichLog(id="live-log", highlight=True, markup=True)
            )
            self._replay_trc()
            return

        if not self._ensure_bus():
            await content.mount(
                Static(
                    "[bold red]No CANable device.[/] "
                    "Connect a device and try again."
                )
            )
            return

        await content.mount(
            Static("[bold]Live Data — All Messages[/]\n", classes="view-title")
        )
        record_label = (
            "STOP RECORDING" if self._trc_writer is not None else "RECORD .TRC"
        )
        await content.mount(Button(record_label, id="live-record"))
        await content.mount(Static("", id="live-record-status"))
        if self._trc_writer is not None:
            self._update_record_status()
        await content.mount(RichLog(id="live-log", highlight=True, markup=True))
        self._read_can_live()
        # Tick the record-status line so the frame counter updates live.
        self._refresh_timer = self.set_interval(0.5, self._update_record_status)

    def _format_decoded_msg(
        self, can_id: int, data: bytes, name: str, decoded: dict[str, object],
        *, time_ms: float | None = None,
    ) -> str:
        """Format a decoded CAN message for the live log."""
        hex_data = " ".join(f"{b:02X}" for b in data)
        time_str = f"[dim]{time_ms:>10.1f} ms[/]  " if time_ms is not None else ""
        parts = [
            f"{time_str}[bold yellow]{name}[/] "
            f"[dim](0x{can_id:03X})[/]  [dim][{hex_data}][/]"
        ]
        for sig, val in sorted(decoded.items()):
            unit = self._signal_unit(can_id, sig)
            unit_str = f" {unit}" if unit else ""
            parts.append(f"  [cyan]{sig}[/]: {format_value(val)}{unit_str}")
        return "\n".join(parts)

    @work(thread=True, exclusive=True, group="can")
    def _replay_trc(self) -> None:
        """Replay trace-file messages into the live log with original timing."""
        worker = get_current_worker()
        if not self._trc_messages:
            self.call_from_thread(self._log_write, "[dim]No messages in trace file.[/]")
            return

        base_time = self._trc_messages[0].time_ms
        replay_start = time.monotonic()

        for msg in self._trc_messages:
            if worker.is_cancelled:
                break

            # Wait to match original timing offset.
            target = (msg.time_ms - base_time) / 1000.0
            elapsed = time.monotonic() - replay_start
            if target > elapsed:
                time.sleep(target - elapsed)
            if worker.is_cancelled:
                break

            result = decode_message(self.db, msg.can_id, msg.data)
            if result is None:
                continue
            name, decoded = result
            text = self._format_decoded_msg(
                msg.can_id, msg.data, name, decoded, time_ms=msg.time_ms,
            )
            self.call_from_thread(self._log_write, text)

        if not worker.is_cancelled:
            self.call_from_thread(
                self._log_write,
                f"\n[bold green]Replay complete — {len(self._trc_messages)} frames.[/]",
            )

    @work(thread=True, exclusive=True, group="can")
    def _read_can_live(self) -> None:
        """Read CAN frames and stream decoded output to the live log."""
        worker = get_current_worker()
        while not worker.is_cancelled:
            try:
                frame = self.bus.recv(timeout=0.1)
            except Exception:
                break
            if frame is None:
                continue

            # Record every frame (pre-decode) so the .trc captures the
            # full bus, including frames not in the DBC.
            if self._trc_writer is not None:
                try:
                    self._trc_writer.write_frame(
                        frame.arbitration_id, frame.data
                    )
                except Exception:
                    pass

            result = decode_message(self.db, frame.arbitration_id, frame.data)
            if result is None:
                continue
            name, decoded = result
            with self._lock:
                self.latest_values[frame.arbitration_id] = (name, decoded)

            text = self._format_decoded_msg(
                frame.arbitration_id, frame.data, name, decoded,
            )
            self.call_from_thread(self._log_write, text)

    def _toggle_recording(self) -> None:
        """Start or stop a .trc recording from the Live Data view."""
        if self._trc_writer is not None:
            path = self._trc_writer_path
            count = self._trc_writer.msg_count
            try:
                self._trc_writer.close()
            except Exception:
                pass
            self._trc_writer = None
            self._trc_writer_path = None
            try:
                btn = self.query_one("#live-record", Button)
                btn.label = "RECORD .TRC"
            except Exception:
                pass
            try:
                status = self.query_one("#live-record-status", Static)
                status.update(
                    f"[dim]Saved [bold]{path.name}[/] "
                    f"({count} frames).[/]"
                )
            except Exception:
                pass
            return

        filename = f"think-diag-{_dt.now():%Y%m%d-%H%M%S}.trc"
        path = Path.cwd() / filename
        try:
            self._trc_writer = TrcWriter(path)
            self._trc_writer_path = path
        except Exception as e:
            try:
                status = self.query_one("#live-record-status", Static)
                status.update(f"[bold red]Failed to open {path.name}: {e}[/]")
            except Exception:
                pass
            self._trc_writer = None
            self._trc_writer_path = None
            return
        try:
            btn = self.query_one("#live-record", Button)
            btn.label = "STOP RECORDING"
        except Exception:
            pass
        self._update_record_status()

    def _update_record_status(self) -> None:
        if self._trc_writer is None or self._trc_writer_path is None:
            return
        try:
            status = self.query_one("#live-record-status", Static)
            status.update(
                f"[bold #ee6644]● REC[/] "
                f"[dim]→ {self._trc_writer_path.name} "
                f"({self._trc_writer.msg_count} frames)[/]"
            )
        except Exception:
            pass

    def _log_write(self, text: str) -> None:
        try:
            self.query_one("#live-log", RichLog).write(text)
        except Exception:
            pass

    # ── table-based views (dashboard / errors / warnings) ─────────────────

    async def _show_table(
        self,
        view_type: str,
        title: str,
        filter_ids: set[int] | None = None,
    ) -> None:
        self._active_view = view_type
        self._view_filter = filter_ids
        content = await self._clear_content()

        if not self._trc_mode and not self._ensure_bus():
            await content.mount(
                Static(
                    "[bold red]No CANable device.[/] "
                    "Connect a device and try again."
                )
            )
            return

        if self._trc_mode:
            title = f"{title}  [dim](trace)[/]"

        await content.mount(
            Static(f"[bold]{title}[/]\n", classes="view-title")
        )
        table = DataTable(id="data-table")
        await content.mount(table)

        if view_type == "errors":
            table.add_columns("Source", "Signal", "Value")
        elif view_type == "warnings":
            table.add_columns("Source", "Signal", "State")
        else:
            _cols = table.add_columns("Message", "Signal", "Value", "Unit")
            self._col_value_key = _cols[2]
            self._dashboard_row_keys = set()

        if self._trc_mode:
            # Data is already in latest_values — fill the table once.
            self._refresh_table()
        else:
            self._read_can_bg()
            self._refresh_timer = self.set_interval(0.5, self._refresh_table)

    @work(thread=True, exclusive=True, group="can")
    def _read_can_bg(self) -> None:
        """Read CAN frames in background, storing latest decoded values."""
        worker = get_current_worker()
        while not worker.is_cancelled:
            try:
                frame = self.bus.recv(timeout=0.1)
            except Exception:
                break
            if frame is None:
                continue

            # Check for BMS reset acknowledgement (0x61F).
            if (
                self._bms_reset_pending
                and frame.arbitration_id == BMS_RESET_ACK_ID
                and bytes(frame.data) == BMS_RESET_ACK_DATA
            ):
                self._bms_reset_pending = False
                self.call_from_thread(self._on_bms_reset_ack)

            result = decode_message(self.db, frame.arbitration_id, frame.data)
            if result is None:
                continue
            name, decoded = result
            with self._lock:
                self.latest_values[frame.arbitration_id] = (name, decoded)

    def _refresh_table(self) -> None:
        """Periodic callback — update the data table from latest values."""
        try:
            table = self.query_one("#data-table", DataTable)
        except Exception:
            return

        with self._lock:
            snapshot = dict(self.latest_values)

        if self._active_view == "errors":
            table.clear()
            self._fill_errors(table, snapshot)
        elif self._active_view == "warnings":
            table.clear()
            self._fill_warnings(table, snapshot)
        else:
            # Dashboard: update in-place — never clears, so scroll position is preserved.
            self._fill_dashboard(table, snapshot)

    def _fill_dashboard(
        self,
        table: DataTable,
        snapshot: dict[int, tuple[str, dict[str, object]]],
    ) -> None:
        wanted: dict[str, tuple] = {}
        for fid in sorted(snapshot):
            if self._view_filter is not None and fid not in self._view_filter:
                continue
            name, decoded = snapshot[fid]
            for sig, val in sorted(decoded.items()):
                unit = self._signal_unit(fid, sig)
                wanted[f"{fid}:{sig}"] = (name, sig, format_value(val), unit)

        for row_key, (name, sig, val_str, unit) in wanted.items():
            if row_key in self._dashboard_row_keys:
                table.update_cell(row_key, self._col_value_key, val_str)
            else:
                table.add_row(name, sig, val_str, unit, key=row_key)
                self._dashboard_row_keys.add(row_key)

        for row_key in self._dashboard_row_keys - wanted.keys():
            table.remove_row(row_key)
        self._dashboard_row_keys &= wanted.keys()

    def _fill_errors(
        self,
        table: DataTable,
        snapshot: dict[int, tuple[str, dict[str, object]]],
    ) -> None:
        count = 0
        for fid, sig_names in self._fault_map.items():
            if fid not in snapshot:
                continue
            name, decoded = snapshot[fid]
            for sig in sig_names:
                if sig not in decoded:
                    continue
                if is_signal_faulted(sig, decoded[sig]):
                    table.add_row(name, sig, format_value(decoded[sig]))
                    count += 1

        # BMS status codes from EDL_Data00 (0x610): non-zero means fault.
        edl = snapshot.get(EDL_DATA00_ID)
        if edl is not None:
            _name, decoded = edl
            contactor = decoded.get("BMS_Contactor_Conditions_Code")
            if contactor is not None:
                code = int(contactor)
                if code != 0:
                    desc = decode_contactor_code(code)
                    table.add_row("EDL_Data00", "BMS_Contactor_Conditions_Code", f"{code} — {desc}")
                    count += 1
            err = decoded.get("BMS_Highest_Err_Reason")
            if err is not None:
                code = int(err)
                if code != 0:
                    desc = decode_err_reason(code)
                    table.add_row("EDL_Data00", "BMS_Highest_Err_Reason", f"{code} — {desc}")
                    count += 1

        # CDCM_PTC PTC_FuelCutOff (0x045): "Normal operation" is OK, anything else is a fault.
        cdcm_ptc = snapshot.get(0x045)
        if cdcm_ptc is not None:
            _name, decoded = cdcm_ptc
            fuel_cutoff = decoded.get("PTC_FuelCutOff")
            if fuel_cutoff is not None:
                val_str = str(fuel_cutoff)
                if val_str != "Normal operation":
                    table.add_row("CDCM_PTC", "PTC_FuelCutOff", val_str)
                    count += 1

        if count == 0:
            table.add_row("--", "No active errors detected", "--")

    def _fill_warnings(
        self,
        table: DataTable,
        snapshot: dict[int, tuple[str, dict[str, object]]],
    ) -> None:
        count = 0
        for fid, sig_names in sorted(self._warning_map.items()):
            if fid not in snapshot:
                continue
            name, decoded = snapshot[fid]
            for sig in sig_names:
                if sig not in decoded:
                    continue
                val = decoded[sig]
                if is_warning_active(val):
                    table.add_row(name, sig, format_value(val))
                    count += 1
        if count == 0:
            table.add_row("--", "No active warnings", "--")

    # ── Charge / Discharge view (table + graph) ──────────────────────────

    def _build_graphable_signals(
        self,
        frame_ids: set[int],
    ) -> list[tuple[int, str, str]]:
        """Enumerate numeric, scalar signals from the given frame IDs.

        Returns a list of (frame_id, signal_name, unit) sorted by frame ID and
        DBC signal order. Enums (signals with choices) and single-bit booleans
        are excluded since they aren't meaningful to plot.
        """
        out: list[tuple[int, str, str]] = []
        if self.db is None:
            return out
        for fid in sorted(frame_ids):
            try:
                msg = self.db.get_message_by_frame_id(fid)
            except KeyError:
                continue
            for sig in msg.signals:
                if sig.choices:
                    continue
                if sig.length <= 1:
                    continue
                out.append((fid, sig.name, sig.unit or ""))
        return out

    def _record_history(
        self,
        snapshot: dict[int, tuple[str, dict[str, object]]],
        frame_ids: set[int],
    ) -> None:
        """Append one sample per graphable signal to its history deque."""
        ts = time.monotonic()
        for fid in frame_ids:
            entry = snapshot.get(fid)
            if entry is None:
                continue
            _name, decoded = entry
            for sig, val in decoded.items():
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    continue
                key = f"{fid}:{sig}"
                hist = self._graph_history.get(key)
                if hist is None:
                    hist = deque(maxlen=20000)
                    self._graph_history[key] = hist
                # Throttle slightly so duplicate ticks don't spam history.
                if not hist or hist[-1][0] < ts - 0.25:
                    hist.append((ts, float(val)))

    def _populate_history_from_trc(self, frame_ids: set[int]) -> None:
        """Pre-fill history from a parsed trace file (uses trc timestamps).

        Loads every sample for the entire trace — no maxlen cap, so long
        drive-cycle files keep all their data and can be viewed at any window.
        Existing history for other frame IDs is preserved so multiple graph
        views (charge/discharge, performance) can coexist.
        """
        # Drop only the keys we're about to repopulate so other views' history
        # survives a re-entry into this view.
        for key in list(self._graph_history):
            try:
                fid = int(key.split(":", 1)[0])
            except ValueError:
                continue
            if fid in frame_ids:
                del self._graph_history[key]

        for msg in self._trc_messages:
            if msg.can_id not in frame_ids:
                continue
            result = decode_message(self.db, msg.can_id, msg.data)
            if result is None:
                continue
            _name, decoded = result
            ts = msg.time_ms / 1000.0
            for sig, val in decoded.items():
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    continue
                key = f"{msg.can_id}:{sig}"
                hist = self._graph_history.get(key)
                if hist is None:
                    hist = deque()
                    self._graph_history[key] = hist
                hist.append((ts, float(val)))

    def _format_window(self, window_s: float | None = None) -> str:
        s = self._graph_window_s if window_s is None else window_s
        if s < 60:
            return f"{int(s)}s"
        if s < 3600:
            return f"{int(s / 60)}m"
        return f"{int(s / 3600)}h"

    _CHART_WIDTH = 60
    _CHART_HEIGHT = 14
    _CHART_FRAME = "#cc8855"
    _CHART_GRID = "#1f2530"
    _CHART_AXIS = "#aabbcc"
    _CHART_PALETTE = (
        "#ffcc44",  # amber
        "#5bb4e5",  # cyan
        "#ee6644",  # red-orange
        "#88cc66",  # green
        "#cc88cc",  # magenta
        "#aabbcc",  # blue-gray
    )

    def _render_chart(
        self,
        graphable: list[tuple[int, str, str]],
        selected_signals: set[str],
        window_s: float,
        *,
        title: str = "POWER STATUS",
    ) -> str:
        """Render an LCARS-style multi-signal time-series chart.

        Each selected signal is normalized to its own min/max and plotted as a
        connected line in its own color on a shared grid. The legend on the
        right shows the current value and absolute range per signal.
        """
        if not selected_signals:
            return (
                "[dim]No signals selected. "
                "Click a signal button above to plot it.[/]"
            )

        if self._trc_mode:
            now = self._trc_messages[-1].time_ms / 1000.0 if self._trc_messages else 0.0
        else:
            now = time.monotonic()

        window = window_s
        W = self._CHART_WIDTH
        H = self._CHART_HEIGHT
        FRAME = self._CHART_FRAME
        GRID = self._CHART_GRID
        AXIS = self._CHART_AXIS
        PALETTE = self._CHART_PALETTE

        # Preserve graphable order for stable signal->color mapping.
        selected: list[tuple[int, str, str]] = [
            (fid, sig, unit)
            for fid, sig, unit in graphable
            if f"{fid}:{sig}" in selected_signals
        ]
        seen = {f"{fid}:{sig}" for fid, sig, _ in selected}
        for key in sorted(selected_signals - seen):
            fid_str, sig = key.split(":", 1)
            fid = int(fid_str)
            selected.append((fid, sig, self._signal_unit(fid, sig)))

        # Per-signal stats and points.
        sig_data: list[dict] = []
        for i, (fid, sig, unit) in enumerate(selected):
            color = PALETTE[i % len(PALETTE)]
            try:
                msg_name = self.db.get_message_by_frame_id(fid).name
            except (KeyError, AttributeError):
                msg_name = f"0x{fid:X}"
            history = self._graph_history.get(f"{fid}:{sig}") or []
            recent = [(t, v) for t, v in history if t >= now - window]
            if recent:
                vals = [v for _, v in recent]
                vmin, vmax = min(vals), max(vals)
                cur = recent[-1][1]
            else:
                vmin = vmax = cur = None
            sig_data.append({
                "color": color, "msg_name": msg_name, "sig": sig, "unit": unit,
                "vmin": vmin, "vmax": vmax, "cur": cur, "recent": recent,
            })

        # Plot grid: each cell is (char, fg_color or None).
        grid: list[list[tuple[str, str | None]]] = [
            [(" ", None) for _ in range(W)] for _ in range(H)
        ]
        # Background grid: dashed horizontal lines at the same rows the
        # Y-axis ticks land on, dashed vertical lines at quartile columns,
        # ┼ at intersections. Drawn before the data so plotted points and
        # connectors overwrite the grid where they overlap.
        NUM_TICKS = 5
        grid_rows = {
            round(i * (H - 1) / (NUM_TICKS - 1)) for i in range(NUM_TICKS)
        }
        grid_cols = {
            round(i * (W - 1) / (NUM_TICKS - 1)) for i in range(NUM_TICKS)
        }
        for r in range(H):
            on_h = r in grid_rows
            for c in range(W):
                on_v = c in grid_cols
                if on_h and on_v:
                    grid[r][c] = ("┼", GRID)
                elif on_h:
                    grid[r][c] = ("┄", GRID)
                elif on_v:
                    grid[r][c] = ("┊", GRID)

        # Plot connected lines per signal.
        bin_size = window / W
        for d in sig_data:
            if not d["recent"] or d["vmin"] is None:
                continue
            rng = (d["vmax"] - d["vmin"]) or 1.0
            col_rows: list[int | None] = [None] * W
            for col in range(W):
                t0 = now - window + col * bin_size
                t1 = t0 + bin_size
                col_vals = [v for (t, v) in d["recent"] if t0 <= t < t1]
                if col_vals:
                    avg = sum(col_vals) / len(col_vals)
                    norm = (avg - d["vmin"]) / rng
                    row = int(round((1 - norm) * (H - 1)))
                    col_rows[col] = max(0, min(H - 1, row))

            # Forward-fill empty columns so the line stays continuous.
            last = None
            for col in range(W):
                if col_rows[col] is None and last is not None:
                    col_rows[col] = last
                elif col_rows[col] is not None:
                    last = col_rows[col]

            # Draw the line: dot at each column, vertical connector on jumps.
            prev = None
            for col in range(W):
                r = col_rows[col]
                if r is None:
                    continue
                if prev is not None and prev != r:
                    lo, hi = (prev, r) if prev < r else (r, prev)
                    for rr in range(lo, hi):
                        grid[rr][col] = ("│", d["color"])
                grid[r][col] = ("●", d["color"])
                prev = r

        # Render plot rows.
        plot_lines: list[str] = []
        for r in range(H):
            buf = []
            for c in range(W):
                ch, color = grid[r][c]
                if color:
                    buf.append(f"[{color}]{ch}[/]")
                else:
                    buf.append(ch)
            plot_lines.append("".join(buf))

        # Y-axis layout: signal[0] (primary) → innermost left axis,
        # signal[1] → right axis, signal[2..] → stacked outward on the left.
        # Each axis shows its own ticks color-matched to the owning signal,
        # since signals are individually normalized.
        LABEL_W = 8
        signals_with_data = [d for d in sig_data if d["vmin"] is not None]
        right_axis = (
            signals_with_data[1] if len(signals_with_data) >= 2 else None
        )
        # left_axes is innermost-first: index 0 is adjacent to the frame.
        left_axes: list[dict] = []
        if signals_with_data:
            left_axes.append(signals_with_data[0])
        left_axes.extend(signals_with_data[2:])

        primary = signals_with_data[0] if signals_with_data else None

        num_ticks = 5
        tick_rows = [
            round(i * (H - 1) / (num_ticks - 1)) for i in range(num_ticks)
        ]

        def _axis_labels(d: dict) -> dict[int, str]:
            rng = (d["vmax"] - d["vmin"]) or 1.0
            labels: dict[int, str] = {}
            for r in tick_rows:
                val = d["vmax"] - (r / (H - 1)) * rng
                labels[r] = f"{val:>{LABEL_W}.2f}"
            return labels

        left_axis_labels = [_axis_labels(d) for d in left_axes]
        right_axis_labels = _axis_labels(right_axis) if right_axis else {}

        n_left = len(left_axes)
        # Reserve at least one column on the left for visual stability.
        LEFT_W = LABEL_W * max(n_left, 1)
        RIGHT_W = LABEL_W if right_axis else 0

        # Legend lines (right-most column).
        # Two lines per signal so message + signal names fit without truncation.
        # Mark which side owns each signal's Y axis.
        legend: list[str] = []
        for d in sig_data:
            if d is right_axis:
                y_marker = " [dim]Y ▶[/]"
            elif any(d is la for la in left_axes):
                y_marker = " [dim]◀ Y[/]"
            else:
                y_marker = ""
            legend.append(f"[{d['color']}]●[/] [bold]{d['sig'][:24]}[/]{y_marker}")
            legend.append(f"   [dim]{d['msg_name'][:30]}[/]")
            if d["cur"] is not None:
                unit_str = f" {d['unit']}" if d["unit"] else ""
                legend.append(
                    f"   [bold {d['color']}]{d['cur']:>9.2f}[/]{unit_str}"
                )
                legend.append(
                    f"   [dim]{d['vmin']:.2f} .. {d['vmax']:.2f}[/]"
                )
            else:
                legend.append("   [dim]no data[/]")
            legend.append("")
        legend.append(f"[bold {FRAME}]WINDOW[/]")
        legend.append(f"   [bold]{self._format_window(window)}[/]")

        # Compose.
        out: list[str] = []
        left_pad = " " * LEFT_W
        bar_w = LEFT_W + W + 2 + RIGHT_W
        bar_title = f" {title}"
        out.append(
            f"[bold #1a1c24 on {FRAME}]{bar_title:<{bar_w}}[/]"
        )
        out.append("")

        # Unit row above the frame: each axis shows its unit, color-matched.
        unit_parts: list[str] = []
        for axis_idx in range(n_left - 1, -1, -1):
            d = left_axes[axis_idx]
            u = d["unit"] or ""
            unit_parts.append(f"[bold {d['color']}]{u:>{LABEL_W}}[/]")
        if n_left == 0:
            unit_parts.append(" " * LABEL_W)
        unit_parts.append(" ")          # over inner frame edge
        unit_parts.append(" " * W)      # over plot
        unit_parts.append(" ")          # over outer frame edge
        if right_axis:
            u = right_axis["unit"] or ""
            unit_parts.append(
                f"[bold {right_axis['color']}]{u:>{LABEL_W}}[/]"
            )
        out.append("".join(unit_parts))

        # Frame top.
        out.append(f"{left_pad}[{FRAME}]╭{'─' * W}╮[/]")

        n_rows = max(H, len(legend))
        for i in range(n_rows):
            legend_part = legend[i] if i < len(legend) else ""
            if i < H:
                # Left axes: outermost to innermost.
                row_parts: list[str] = []
                for axis_idx in range(n_left - 1, -1, -1):
                    d = left_axes[axis_idx]
                    labels = left_axis_labels[axis_idx]
                    if i in labels:
                        row_parts.append(
                            f"[bold {d['color']}]{labels[i]}[/]"
                        )
                    else:
                        row_parts.append(" " * LABEL_W)
                if n_left == 0:
                    row_parts.append(" " * LABEL_W)
                # Inner frame edge: ┤ when innermost left axis has a tick here.
                inner_has_tick = n_left > 0 and i in left_axis_labels[0]
                inner_char = "┤" if inner_has_tick else "│"
                row_parts.append(f"[{FRAME}]{inner_char}[/]")
                row_parts.append(plot_lines[i])
                # Outer frame edge: ├ when right axis has a tick here.
                outer_has_tick = right_axis is not None and i in right_axis_labels
                outer_char = "├" if outer_has_tick else "│"
                row_parts.append(f"[{FRAME}]{outer_char}[/]")
                if right_axis:
                    if i in right_axis_labels:
                        row_parts.append(
                            f"[bold {right_axis['color']}]"
                            f"{right_axis_labels[i]}[/]"
                        )
                    else:
                        row_parts.append(" " * LABEL_W)
                row_parts.append(f"   {legend_part}")
                out.append("".join(row_parts))
            else:
                pad_w = LEFT_W + 1 + W + 1 + RIGHT_W
                out.append(f"{' ' * pad_w}   {legend_part}")

        # Frame bottom.
        out.append(f"{left_pad}[{FRAME}]╰{'─' * W}╯[/]")

        # X-axis time labels: -window, -half, now (positioned within W+2).
        win_label = f"-{self._format_window(window)}"
        half = window / 2
        if half < 60:
            half_label = f"-{int(half)}s"
        elif half < 3600:
            half_label = f"-{int(half / 60)}m"
        else:
            half_label = f"-{int(half / 3600)}h"
        right_label = "now"
        plain = [" "] * (W + 2)
        for i, ch in enumerate(win_label):
            if i < len(plain):
                plain[i] = ch
        mid_start = (W + 2) // 2 - len(half_label) // 2
        for i, ch in enumerate(half_label):
            if 0 <= mid_start + i < len(plain):
                plain[mid_start + i] = ch
        for i, ch in enumerate(right_label):
            pos = (W + 2) - len(right_label) + i
            if 0 <= pos < len(plain):
                plain[pos] = ch
        out.append(f"{left_pad}[{AXIS}]{''.join(plain)}[/]")

        return "\n".join(out)

    # ── Performance gauges ───────────────────────────────────────────────

    _GAUGE_W = 27         # gauge card width in cells
    _GAUGE_H = 9          # arc body rows (excluding title and value rows)
    _GAUGE_CX = 13        # pivot column (0-indexed within W)
    _GAUGE_RX = 10.0      # horizontal radius
    _GAUGE_RY = 6.0       # vertical radius (smaller because rows are taller)
    _GAUGE_FRAME = "#cc8855"
    _GAUGE_DIM = "#3b4354"
    _GAUGE_PALETTE = (
        "#ffcc44",  # amber
        "#5bb4e5",  # cyan
        "#ee6644",  # red-orange
        "#88cc66",  # green
        "#cc88cc",  # magenta
        "#aabbcc",  # blue-gray
    )

    @staticmethod
    def _visible_len(s: str) -> int:
        """Visible width of a Rich-markup string."""
        return len(re.sub(r"\[/?[^\]]*\]", "", s))

    @classmethod
    def _center_visible(cls, s: str, width: int) -> str:
        """Center a Rich-markup string within `width` visible columns."""
        visible = cls._visible_len(s)
        pad = max(0, width - visible)
        left = pad // 2
        right = pad - left
        return f"{' ' * left}{s}{' ' * right}"

    @staticmethod
    def _format_tick(val: float) -> str:
        """Compact integer label for a gauge tick value.

        Tick positions don't have to land on round numbers, but the eye
        reads the needle's position relative to the nearest tick, not the
        precise label — so we always round to integer to keep cards tight.
        """
        return f"{int(round(val))}"

    def _render_gauge(
        self,
        label: str,
        value: float | None,
        vmin: float,
        vmax: float,
        unit: str,
        *,
        secondary: str = "",
        color: str = "#ffcc44",
    ) -> list[str]:
        """Render one half-circle analog gauge.

        Returns a list of Rich-markup lines. Every line has visible width
        `_GAUGE_W` so cards can be tiled side-by-side. The needle position
        is interpolated between vmin (left, 180°) and vmax (right, 0°);
        passing vmin > vmax produces a reversed scale automatically.
        """
        W = self._GAUGE_W
        H = self._GAUGE_H
        cx = self._GAUGE_CX
        cy = H - 1
        Rx = self._GAUGE_RX
        Ry = self._GAUGE_RY
        FRAME = self._GAUGE_FRAME
        DIM = self._GAUGE_DIM

        grid: list[list[tuple[str, str | None]]] = [
            [(" ", None) for _ in range(W)] for _ in range(H)
        ]

        def put(row: int, col: int, ch: str, c: str | None) -> None:
            if 0 <= row < H and 0 <= col < W:
                grid[row][col] = (ch, c)

        def put_string(row: int, col: int, txt: str, c: str | None) -> None:
            for i, ch in enumerate(txt):
                put(row, col + i, ch, c)

        # 1. Background arc — dim dotted curve at r_frac=1.0.
        SAMPLES = 360
        arc_cells: set[tuple[int, int]] = set()
        for s in range(SAMPLES):
            t = math.pi * s / (SAMPLES - 1)
            col_f = cx - Rx * math.cos(t)
            row_f = cy - Ry * math.sin(t)
            arc_cells.add((int(round(row_f)), int(round(col_f))))
        for ri, ci in arc_cells:
            put(ri, ci, "·", DIM)

        # 2. Tick marks: 5 majors, 4 minors between them.
        NUM_MAJOR = 5
        major_angles: list[float] = []
        for i in range(NUM_MAJOR):
            f = i / (NUM_MAJOR - 1)
            t = math.pi * f
            major_angles.append(t)
            for r_step in range(4):
                r_frac = 0.86 + r_step * 0.045
                col_f = cx - Rx * r_frac * math.cos(t)
                row_f = cy - Ry * r_frac * math.sin(t)
                put(int(round(row_f)), int(round(col_f)), "·", FRAME)
        for i in range(NUM_MAJOR - 1):
            f = (i + 0.5) / (NUM_MAJOR - 1)
            t = math.pi * f
            for r_step in range(2):
                r_frac = 0.92 + r_step * 0.04
                col_f = cx - Rx * r_frac * math.cos(t)
                row_f = cy - Ry * r_frac * math.sin(t)
                put(int(round(row_f)), int(round(col_f)), "·", DIM)

        # 3. Numeric labels just outside the arc, color-matched to frame.
        for i, t in enumerate(major_angles):
            f = i / (NUM_MAJOR - 1)
            val = vmin + f * (vmax - vmin)
            txt = self._format_tick(val)
            r_frac = 1.18
            col_c = cx - Rx * r_frac * math.cos(t)
            row_c = cy - Ry * r_frac * math.sin(t)
            start_col = int(round(col_c - (len(txt) - 1) / 2))
            row = int(round(row_c))
            put_string(row, start_col, txt, FRAME)

        # 4. Needle from pivot outward, plus pivot dot.
        # Cover r_frac from 0 → 0.82 so the line stays connected to the pivot
        # even at near-horizontal angles where one row spans many columns.
        # The pivot is drawn last so it overwrites the inner end of the line.
        if value is not None and vmax != vmin:
            frac = (value - vmin) / (vmax - vmin)
            f_clamped = max(0.0, min(1.0, frac))
            t = math.pi * f_clamped
            for s in range(80):
                r_frac = (s / 79) * 0.82
                col_f = cx - Rx * r_frac * math.cos(t)
                row_f = cy - Ry * r_frac * math.sin(t)
                put(int(round(row_f)), int(round(col_f)), "▪", color)
            put(cy, cx, "●", color)
        else:
            put(cy, cx, "○", DIM)

        # 5. Compose body, then title and digital readout above/below.
        body: list[str] = []
        for row in range(H):
            parts: list[str] = []
            for col in range(W):
                ch, c = grid[row][col]
                if c:
                    parts.append(f"[{c}]{ch}[/]")
                else:
                    parts.append(ch)
            body.append("".join(parts))

        title = self._center_visible(f"[bold {FRAME}]{label}[/]", W)
        if value is not None:
            val_line = self._center_visible(
                f"[bold {color}]{value:>7.2f}[/] [dim {color}]{unit}[/]", W
            )
        else:
            val_line = self._center_visible(
                f"[dim]--[/] [dim]{unit}[/]", W
            )
        if secondary:
            sec_line = self._center_visible(f"[dim]{secondary}[/]", W)
        else:
            sec_line = " " * W

        return [title, *body, val_line, sec_line]

    def _render_performance_gauges(
        self,
        snapshot: dict[int, tuple[str, dict[str, object]]],
    ) -> str:
        """Render all performance gauges as a 3x2 tiled grid."""
        GAP = "  "
        PALETTE = self._GAUGE_PALETTE
        W = self._GAUGE_W

        cards: list[list[str]] = []
        for i, cfg in enumerate(PERFORMANCE_GAUGE_CONFIG):
            color = PALETTE[i % len(PALETTE)]
            raw_val: float | None = None
            entry = snapshot.get(cfg["frame_id"])
            if entry is not None:
                _name, decoded = entry
                v = decoded.get(cfg["signal"])
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    raw_val = float(v)

            secondary = ""
            kind = cfg.get("kind")
            if kind == "reserve":
                if raw_val is None:
                    gauge_val: float | None = None
                else:
                    drawn = max(0.0, raw_val)
                    reserve = 100.0 * (1.0 - drawn / POWER_RESERVE_MAX_AMPS)
                    gauge_val = max(0.0, min(100.0, reserve))
                    secondary = f"{raw_val:>6.1f} {cfg.get('raw_unit', '')}"
            else:
                gauge_val = raw_val

            cards.append(
                self._render_gauge(
                    cfg["label"], gauge_val,
                    cfg["vmin"], cfg["vmax"], cfg["unit"],
                    secondary=secondary, color=color,
                )
            )

        rendered_rows: list[str] = []
        PER_ROW = 3
        for row_start in range(0, len(cards), PER_ROW):
            row_cards = cards[row_start:row_start + PER_ROW]
            n_lines = max(len(c) for c in row_cards)
            for line_idx in range(n_lines):
                parts: list[str] = []
                for card in row_cards:
                    if line_idx < len(card):
                        parts.append(card[line_idx])
                    else:
                        parts.append(" " * W)
                rendered_rows.append(GAP.join(parts))
            rendered_rows.append("")

        return "\n".join(rendered_rows)

    def _build_perf_graphable(self) -> list[tuple[int, str, str]]:
        """Performance graph signals — exactly the six gauge metrics."""
        out: list[tuple[int, str, str]] = []
        for cfg in PERFORMANCE_GAUGE_CONFIG:
            fid = cfg["frame_id"]
            sig = cfg["signal"]
            unit = self._signal_unit(fid, sig)
            out.append((fid, sig, unit))
        return out

    async def _show_performance(self) -> None:
        """Performance view: analog gauges, data table, or live graph."""
        self._active_view = "performance"
        self._view_filter = PERFORMANCE_IDS
        content = await self._clear_content()

        if not self._trc_mode and not self._ensure_bus():
            await content.mount(
                Static(
                    "[bold red]No CANable device.[/] "
                    "Connect a device and try again."
                )
            )
            return

        title = "Performance"
        if self._trc_mode:
            title += "  [dim](trace)[/]"
        await content.mount(Static(f"[bold]{title}[/]\n", classes="view-title"))

        # Three-button mode switcher; the active mode wears the -on class.
        mode_buttons = [
            Static("Mode:", classes="perf-row-label"),
        ]
        for mode_id, mode_label in (
            ("gauges", "GAUGES"),
            ("table", "TABLE"),
            ("graph", "GRAPH"),
        ):
            cls = (
                "perf-mode-btn -on"
                if self._perf_view_mode == mode_id
                else "perf-mode-btn"
            )
            mode_buttons.append(
                Button(mode_label, id=f"perf-mode-{mode_id}", classes=cls)
            )
        await content.mount(Horizontal(*mode_buttons, classes="perf-row"))

        if self._perf_view_mode == "gauges":
            await content.mount(Static(id="perf-gauges", markup=True))
        elif self._perf_view_mode == "graph":
            self._perf_graphable = self._build_perf_graphable()
            if not self._perf_graph_signals and self._perf_graphable:
                # Default selection: voltage and the (raw) current signal.
                for target in ("sys_voltage", "sys_current"):
                    for fid, sig_name, _ in self._perf_graphable:
                        if sig_name == target:
                            self._perf_graph_signals.add(f"{fid}:{sig_name}")
                            break
            await self._mount_graph_controls(
                content,
                self._perf_graphable,
                self._perf_graph_signals,
                self._perf_graph_window_s,
                prefix="perf",
            )
            await content.mount(Static(id="perf-chart", markup=True))
        else:
            table = DataTable(id="data-table")
            await content.mount(table)
            cols = table.add_columns("Message", "Signal", "Value", "Unit")
            self._col_value_key = cols[2]
            self._dashboard_row_keys = set()

        if self._trc_mode:
            if self._perf_view_mode == "graph":
                self._populate_history_from_trc(PERFORMANCE_GRAPH_IDS)
            self._refresh_performance()
            self._refresh_timer = self.set_interval(
                0.5, self._refresh_performance
            )
        else:
            self._read_can_bg()
            self._refresh_timer = self.set_interval(
                0.5, self._refresh_performance
            )

    def _refresh_performance(self) -> None:
        """Periodic callback: update gauges, table, or live graph."""
        with self._lock:
            snapshot = dict(self.latest_values)

        # Always record perf-frame history while the view is open so the
        # graph has data ready as soon as the user switches to it.
        if not self._trc_mode:
            self._record_history(snapshot, PERFORMANCE_GRAPH_IDS)

        if self._perf_view_mode == "gauges":
            try:
                widget = self.query_one("#perf-gauges", Static)
                widget.update(self._render_performance_gauges(snapshot))
            except Exception:
                pass
        elif self._perf_view_mode == "graph":
            try:
                chart = self.query_one("#perf-chart", Static)
                chart.update(
                    self._render_chart(
                        self._perf_graphable,
                        self._perf_graph_signals,
                        self._perf_graph_window_s,
                        title="PERFORMANCE",
                    )
                )
            except Exception:
                pass
        else:
            try:
                table = self.query_one("#data-table", DataTable)
                self._fill_dashboard(table, snapshot)
            except Exception:
                pass

    async def _show_charge_discharge(self) -> None:
        """Charge/Discharge view: data table or live multi-signal graph."""
        self._active_view = "charge_discharge"
        self._view_filter = CHARGE_DISCHARGE_IDS
        content = await self._clear_content()

        if not self._trc_mode and not self._ensure_bus():
            await content.mount(
                Static(
                    "[bold red]No CANable device.[/] "
                    "Connect a device and try again."
                )
            )
            return

        self._graphable = self._build_graphable_signals(CHARGE_DISCHARGE_GRAPH_IDS)
        if not self._graph_signals and self._graphable:
            # Default selection: voltage + current (best proxy for power).
            for target in ("voltage", "current"):
                for fid, sig_name, _ in self._graphable:
                    if target in sig_name.lower():
                        self._graph_signals.add(f"{fid}:{sig_name}")
                        break
            if not self._graph_signals:
                for fid, sig_name, _ in self._graphable[:2]:
                    self._graph_signals.add(f"{fid}:{sig_name}")

        title = "Charge / Discharge"
        if self._trc_mode:
            title += "  [dim](trace)[/]"
        await content.mount(Static(f"[bold]{title}[/]\n", classes="view-title"))

        toggle_label = "HIDE GRAPH" if self._graph_mode else "SHOW GRAPH"
        await content.mount(Button(toggle_label, id="cg-toggle"))

        if self._graph_mode:
            await self._mount_graph_controls(
                content,
                self._graphable,
                self._graph_signals,
                self._graph_window_s,
                prefix="cg",
            )
            await content.mount(Static(id="cg-chart", markup=True))
        else:
            table = DataTable(id="data-table")
            await content.mount(table)
            cols = table.add_columns("Message", "Signal", "Value", "Unit")
            self._col_value_key = cols[2]
            self._dashboard_row_keys = set()

        if self._trc_mode:
            if self._graph_mode:
                # Repopulate so a fresh trace load gets samples even if other
                # views had already populated unrelated frame IDs.
                self._populate_history_from_trc(CHARGE_DISCHARGE_GRAPH_IDS)
            self._refresh_charge_discharge()
            # Keep the chart re-rendering on a timer so any state change
            # (signal toggle, window change) shows up promptly and the view
            # feels live rather than frozen.
            self._refresh_timer = self.set_interval(
                0.5, self._refresh_charge_discharge
            )
        else:
            self._read_can_bg()
            self._refresh_timer = self.set_interval(
                0.5, self._refresh_charge_discharge
            )

    async def _mount_graph_controls(
        self,
        content: Vertical,
        graphable: list[tuple[int, str, str]],
        selected: set[str],
        window_s: float,
        *,
        prefix: str,
    ) -> None:
        """Mount window-buttons and one toggle button per graphable signal.

        `prefix` is "cg" (charge/discharge) or "perf" (performance) — it
        scopes the button IDs and CSS classes so each view's controls are
        independently targetable in the dispatch handler.
        """
        win_children: list = [Static("Window:", classes=f"{prefix}-row-label")]
        for label, secs in (
            ("30s", 30),
            ("1m", 60),
            ("5m", 300),
            ("15m", 900),
            ("30m", 1800),
            ("1h", 3600),
            ("3h", 10800),
            ("6h", 21600),
        ):
            cls = f"{prefix}-btn -on" if window_s == secs else f"{prefix}-btn"
            win_children.append(Button(label, id=f"{prefix}-win-{secs}", classes=cls))
        await content.mount(Horizontal(*win_children, classes=f"{prefix}-row"))

        signals_box = Vertical(id=f"{prefix}-signals")
        await content.mount(signals_box)

        # Group signals by frame ID, one row per group, multiple buttons per row.
        # Long messages may exceed the row width; the parent container scrolls.
        by_fid: dict[int, list[tuple[int, str, str]]] = {}
        for idx, (fid, sig_name, unit) in enumerate(graphable):
            by_fid.setdefault(fid, []).append((idx, sig_name, unit))

        for fid in sorted(by_fid):
            try:
                msg_name = self.db.get_message_by_frame_id(fid).name
            except (KeyError, AttributeError):
                msg_name = f"0x{fid:X}"
            row_children: list = [
                Static(f"{msg_name[:14]}:", classes=f"{prefix}-row-label")
            ]
            for idx, sig_name, _unit in by_fid[fid]:
                key = f"{fid}:{sig_name}"
                cls = f"{prefix}-btn -on" if key in selected else f"{prefix}-btn"
                row_children.append(
                    Button(sig_name[:18], id=f"{prefix}-sig-{idx}", classes=cls)
                )
            await signals_box.mount(Horizontal(*row_children, classes=f"{prefix}-row"))

    def _refresh_charge_discharge(self) -> None:
        """Periodic callback: record history then update table or chart."""
        with self._lock:
            snapshot = dict(self.latest_values)

        if not self._trc_mode:
            self._record_history(snapshot, CHARGE_DISCHARGE_GRAPH_IDS)

        if self._graph_mode:
            try:
                chart = self.query_one("#cg-chart", Static)
                chart.update(
                    self._render_chart(
                        self._graphable,
                        self._graph_signals,
                        self._graph_window_s,
                    )
                )
            except Exception:
                pass
        else:
            try:
                table = self.query_one("#data-table", DataTable)
                self._fill_dashboard(table, snapshot)
            except Exception:
                pass

    # ── BMS status view ──────────────────────────────────────────────────

    async def _show_bms_status(self) -> None:
        self._active_view = "bms_status"
        self._view_filter = {EDL_DATA00_ID, 0x611}
        content = await self._clear_content()

        if not self._trc_mode and not self._ensure_bus():
            await content.mount(
                Static(
                    "[bold red]No CANable device.[/] "
                    "Connect a device and try again."
                )
            )
            return

        title = "BMS Status (EDL_Data00/01 — 0x610, 0x611)"
        if self._trc_mode:
            title += "  [dim](trace)[/]"

        await content.mount(
            Static(f"[bold]{title}[/]\n", classes="view-title")
        )
        await content.mount(
            Static("BMS Reset Required\nService Category Fault detected", id="bms-reset-banner")
        )
        await content.mount(
            Button("RESET BMS", id="btn-bms-reset")
        )
        table = DataTable(id="data-table")
        await content.mount(table)
        _cols = table.add_columns("Signal", "Code", "Status", "Description")
        self._col_value_key = _cols[1]  # update "Code" column in-place
        self._bms_status_col_status = _cols[2]
        self._bms_status_col_desc = _cols[3]
        self._dashboard_row_keys = set()

        if self._trc_mode:
            self._refresh_bms_status()
        else:
            self._read_can_bg()
            self._refresh_timer = self.set_interval(0.5, self._refresh_bms_status)

    def _refresh_bms_status(self) -> None:
        """Update the BMS status table from latest values."""
        try:
            table = self.query_one("#data-table", DataTable)
        except Exception:
            return

        with self._lock:
            snapshot = dict(self.latest_values)

        edl = snapshot.get(EDL_DATA00_ID)
        if edl is None:
            if "no_data" not in self._dashboard_row_keys:
                table.add_row("--", "--", "--", "No EDL_Data00 (0x610) received", key="no_data")
                self._dashboard_row_keys.add("no_data")
            return

        # Remove placeholder if real data arrived.
        if "no_data" in self._dashboard_row_keys:
            table.remove_row("no_data")
            self._dashboard_row_keys.discard("no_data")

        _name, decoded = edl

        contactor_val = decoded.get("BMS_Contactor_Conditions_Code")
        err_val = decoded.get("BMS_Highest_Err_Reason")

        contactor_code = int(contactor_val) if contactor_val is not None else None
        err_code = int(err_val) if err_val is not None else None

        # Toggle the reset banner and button based on service fault status.
        service_fault = needs_bms_reset(contactor_code, err_code)
        try:
            banner = self.query_one("#bms-reset-banner", Static)
            reset_btn = self.query_one("#btn-bms-reset", Button)
            if service_fault:
                banner.add_class("visible")
                # Only show the button if it hasn't already succeeded.
                if not reset_btn.has_class("success"):
                    reset_btn.add_class("visible")
            else:
                banner.remove_class("visible")
                reset_btn.remove_class("visible")
                reset_btn.remove_class("success")
        except Exception:
            pass

        rows: list[tuple[str, str, str, str, str]] = []

        if contactor_code is not None:
            desc = decode_contactor_code(contactor_code)
            status = "[green]OK[/]" if contactor_code == 0 else "[red]FAULT[/]"
            rows.append(("contactor", "Contactor Conditions", str(contactor_code), status, desc))

        if err_code is not None:
            desc = decode_err_reason(err_code)
            status = "[green]OK[/]" if err_code == 0 else "[red]FAULT[/]"
            rows.append(("err_reason", "Highest Error Reason", str(err_code), status, desc))

        # Also show other EDL_Data00 signals for context.
        for sig, val in sorted(decoded.items()):
            if sig in ("BMS_Contactor_Conditions_Code", "BMS_Highest_Err_Reason"):
                continue
            rows.append((f"sig_{sig}", sig, format_value(val), "", ""))

        # EDL_Data01 (0x611) signals: SOC, cell voltages, etc.
        edl01 = snapshot.get(0x611)
        if edl01 is not None:
            _name01, decoded01 = edl01
            for sig, val in sorted(decoded01.items()):
                rows.append((f"edl01_{sig}", sig, format_value(val), "", ""))

        for row_key, label, code_str, status_str, desc in rows:
            if row_key in self._dashboard_row_keys:
                table.update_cell(row_key, self._col_value_key, code_str)
                table.update_cell(row_key, self._bms_status_col_status, status_str)
                table.update_cell(row_key, self._bms_status_col_desc, desc)
            else:
                table.add_row(label, code_str, status_str, desc, key=row_key)
                self._dashboard_row_keys.add(row_key)

    def _send_bms_reset(self) -> None:
        """Send the 0x61E reset command and update the button to show pending state."""
        if self.bus is None or self._trc_mode:
            return
        try:
            reset_btn = self.query_one("#btn-bms-reset", Button)
            reset_btn.label = "SENDING RESET..."
            reset_btn.disabled = True
        except Exception:
            pass

        self._bms_reset_pending = True
        try:
            send_can_frame(self.bus, BMS_RESET_ID, BMS_RESET_DATA)
        except Exception:
            self._bms_reset_pending = False
            try:
                reset_btn = self.query_one("#btn-bms-reset", Button)
                reset_btn.label = "RESET FAILED — TRY AGAIN"
                reset_btn.disabled = False
            except Exception:
                pass

    def _on_bms_reset_ack(self) -> None:
        """Called from the CAN reader thread when 0x61F ack is received."""
        try:
            reset_btn = self.query_one("#btn-bms-reset", Button)
            reset_btn.label = "RESET SUCCESSFUL"
            reset_btn.disabled = True
            reset_btn.remove_class("visible")
            reset_btn.add_class("success")
        except Exception:
            pass

        # Refresh the page after 5 seconds to show cleared status.
        self.set_timer(5.0, self._refresh_after_bms_reset)

    async def _refresh_after_bms_reset(self) -> None:
        """Re-open the BMS status view to reflect cleared faults."""
        if self._active_view == "bms_status":
            await self._show_bms_status()

    # ── lifecycle ─────────────────────────────────────────────────────────

    def action_quit(self) -> None:
        self._stop_can()
        if self._trc_writer is not None:
            try:
                self._trc_writer.close()
            except Exception:
                pass
            self._trc_writer = None
        self._disconnect_bus()
        self.exit()


def run_tui(
    dbc_path: str | None = None,
    trc_path: str | None = None,
    tty_baudrate: int = 2_000_000,
) -> None:
    """Launch the Think-Diag TUI."""
    app = ThinkDiagApp(dbc_path=dbc_path, trc_path=trc_path, tty_baudrate=tty_baudrate)
    app.run()
