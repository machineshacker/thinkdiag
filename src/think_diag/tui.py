"""Textual TUI for Think-Diag."""

from __future__ import annotations

import asyncio
import math
import re
import time
from bisect import bisect_right
from pathlib import Path
from threading import Lock

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.events import Click
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, DataTable, RichLog, Static
from textual.worker import get_current_worker
from textual import work

from think_diag.charting import (
    BrailleCanvas,
    SignalHistory,
    bin_series,
    dim_color,
    nice_axis,
    tick_decimals,
)
from think_diag.bms_codes import (
    EDL_DATA00_ID,
    decode_contactor_code,
    decode_err_reason,
    needs_bms_reset,
)
from think_diag.cdcm import (
    CDCM_DIAG_REQ_ID,
    CDCM_DIAG_RESP_ID,
    CDCM_ERROR_ID,
    CDCM_PTC_ID,
    CDCM_RESET_DATA,
    cdcm_fault_reasons,
    parse_cdcm_reset_response,
)
from datetime import datetime as _dt

from think_diag.can import (
    BMS_RESET_ACK_DATA,
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    TrcMessage,
    TrcWriter,
    connect_bus,
    decode_message,
    find_fault_signals,
    find_warning_signals,
    is_signal_faulted,
    is_warning_active,
    load_dbc,
    parse_trc_file,
    send_can_frame,
)
from think_diag.elm327 import ELM327_DEFAULT_BAUD, Elm327Bus, find_elm327_ports
from think_diag.trace import (
    TraceEvent,
    TraceTimeline,
    add_recent_trace,
    default_trace_dirs,
    format_trace_time,
    load_recent_traces,
)
from think_diag.trace_picker import LIVE_CAN, TracePickerScreen


THINK_LOGO = r"""
                                  .&&&;
      :$&&&&&&&&&&&:&&&&;  $&&&& &&&&&  :&&&&&  &&&&:&&&&&  $&&&&&
     $$$$&&&&&$$$$+&&&&&   &&&&&;&&&&+$&&&&&&&:.&&&&;&&&&$&&&&&:
         &&&&&    ;&&&&&&&&&&&& &&&&& &&&&+&&&$&&&&:&&&&&&&&&$
        $&&&&     &&&&&   &&&&Xx&&&& &&&&::&&&&&&&&.&&&&x:&&&&&
        &&&&&    $&&&&.  &&&   &&$   &&&&  &&&&&&& &&&&&   &&&&&.
                               &&&&
                              $&&$&
"""


def format_value(value: object) -> str:
    """Format a signal value for display."""
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return f"{value:.4g}"
    return str(value)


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
# POWER_RESERVE_MAX_AMPS.  vmin > vmax gives a reversed scale (DOD).
#
# fmt:   format spec for the digital readout.
# zones: (lo, hi, level) bands in gauge units, lo/hi None = open-ended;
#        level is "warn" or "crit".  The arc is tinted with these bands and
#        the needle/readout turn amber/red while the value is inside one.
#        NOTE: thresholds are conservative placeholders, not values from the
#        Think service docs — tune them for your pack chemistry.
PERFORMANCE_GAUGE_CONFIG: list[dict] = [
    {
        "label": "PACK VOLTAGE",
        "frame_id": 769,
        "signal": "sys_voltage",
        "vmin": 240.0,
        "vmax": 405.0,
        "unit": "V",
        "fmt": ".1f",
        "zones": [(None, 260.0, "crit"), (260.0, 285.0, "warn"), (395.0, None, "warn")],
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
        "fmt": ".0f",
        "zones": [(None, 10.0, "crit"), (10.0, 25.0, "warn")],
    },
    {
        "label": "AMBIENT TEMP",
        "frame_id": 611,
        "signal": "SLI_AmbientTemperature",
        "vmin": -10.0,
        "vmax": 50.0,
        "unit": "°C",
        "fmt": ".1f",
        "zones": [(None, 0.0, "warn"), (40.0, None, "warn")],
    },
    {
        "label": "PACK TEMP",
        "frame_id": 769,
        "signal": "sys_tempMean",
        "vmin": -10.0,
        "vmax": 50.0,
        "unit": "°C",
        "fmt": ".1f",
        "zones": [(None, 0.0, "warn"), (40.0, 45.0, "warn"), (45.0, None, "crit")],
    },
    {
        "label": "DEPTH OF DISCHARGE",
        "frame_id": 769,
        "signal": "sys_dod",
        "vmin": 100.0,
        "vmax": 0.0,
        "unit": "%",
        "fmt": ".0f",
        "zones": [(80.0, 90.0, "warn"), (90.0, None, "crit")],
    },
    {
        "label": "VEHICLE SPEED",
        "frame_id": 611,
        "signal": "VehicleSpeed",
        "vmin": 0.0,
        "vmax": 140.0,
        "unit": "kph",
        "fmt": ".0f",
    },
]

# A gauge greys out when its frame hasn't been seen for this long.
# Gauge frames normally arrive at 5 Hz (0x301) and 2 Hz (0x263).
GAUGE_STALE_AFTER_S: float = 2.5


def gauge_zone_level(value: float | None, zones: list | None) -> str | None:
    """'crit', 'warn' or None for ``value`` against a gauge's zone list."""
    if value is None or not zones:
        return None
    level = None
    for lo, hi, lvl in zones:
        if (lo is None or value >= lo) and (hi is None or value < hi):
            if lvl == "crit":
                return "crit"
            level = lvl
    return level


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

# Seconds to wait for the 0x77E / 0x61F replies during a CDCM reset.
CDCM_RESET_TIMEOUT_S = 3.0
# CDCM reset stages while frames are in flight (see ThinkDiagApp._cdcm_reset_stage).
CDCM_RESET_BUSY = frozenset({"cdcm", "cdcm-reply", "bms", "bms-reply"})

# Trace playback speeds cycled with -/+.
REPLAY_SPEEDS: tuple[float, ...] = (0.25, 1.0, 4.0, 16.0, 64.0)
# Playback timer period (s) and the most frames written to the replay log
# per tick — at high speeds the rest are summarised as "skipped".
REPLAY_TICK_S = 0.1
REPLAY_LOG_MAX_PER_TICK = 100
# Frames shown in the replay log for context after a seek.
REPLAY_LOG_BACKLOG = 20


class TimelineBar(Widget):
    """Trace position strip: play state, progress bar, time and key hints.

    Clicking the progress bar posts a Seek message with the clicked fraction.
    """

    class Seek(Message):
        def __init__(self, fraction: float) -> None:
            super().__init__()
            self.fraction = fraction

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._state: dict | None = None
        self._bar_x0 = 0
        self._bar_w = 0

    def set_state(
        self,
        *,
        playing: bool,
        speed: float,
        pos_s: float,
        duration_s: float,
        frame: int,
        frames: int,
        events: int,
    ) -> None:
        self._state = dict(
            playing=playing, speed=speed, pos_s=pos_s, duration_s=duration_s,
            frame=frame, frames=frames, events=events,
        )
        self.refresh()

    def render(self) -> Text:
        st = self._state
        if st is None:
            return Text("")
        icon = "▶" if st["playing"] else "❚❚"
        left = f" {icon} {st['speed']:g}×  "
        right = (
            f"  {format_trace_time(st['pos_s'])} / "
            f"{format_trace_time(st['duration_s'])}"
            f"   frame {st['frame']:,}/{st['frames']:,}"
            f"   faults {st['events']}"
        )
        width = self.size.width or 100
        bar_w = max(10, width - len(left) - len(right))
        frac = st["pos_s"] / st["duration_s"] if st["duration_s"] > 0 else 1.0
        filled = round(max(0.0, min(1.0, frac)) * (bar_w - 1))
        self._bar_x0, self._bar_w = len(left), bar_w

        text = Text()
        text.append(left, style="bold #ffcc44" if st["playing"] else "bold #aabbcc")
        text.append("━" * filled, style="#cc8855")
        text.append("●", style="bold #ffcc44")
        text.append("─" * (bar_w - 1 - filled), style="#3b4354")
        text.append(right, style="#ccddef")
        text.append(
            "\n space play/pause  ←/→ 1s  shift+←/→ 10s  -/+ speed  "
            "home/end  f/F next/prev fault  o open trace",
            style="#667788",
        )
        return text

    def on_click(self, event: Click) -> None:
        if event.y == 0 and self._bar_x0 <= event.x < self._bar_x0 + self._bar_w:
            frac = (event.x - self._bar_x0) / max(1, self._bar_w - 1)
            self.post_message(self.Seek(max(0.0, min(1.0, frac))))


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
        height: 1fr;
        padding: 1 2;
        background: #0a0a14;
    }

    #live-record-row {
        height: auto;
    }

    #live-replay {
        margin-left: 2;
    }

    #trace-bar {
        height: 2;
        background: #12141c;
        display: none;
    }

    #trace-bar.visible {
        display: block;
    }

    /* Amber — opens the trace picker */
    #btn-trace {
        background: #cc8855;
        color: #1a1c24;
    }
    #btn-trace:hover {
        background: #ddaa77;
        color: #1a1c24;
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

    #bms-reset-banner, #cdcm-reset-banner {
        background: #cc2222;
        color: #ffffff;
        text-style: bold;
        text-align: center;
        padding: 1 2;
        margin-bottom: 0;
        display: none;
    }

    #bms-reset-banner.visible, #cdcm-reset-banner.visible {
        display: block;
    }

    #btn-bms-reset, #btn-cdcm-reset {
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

    #btn-bms-reset.visible, #btn-cdcm-reset.visible {
        display: block;
    }

    #btn-bms-reset:hover, #btn-cdcm-reset:hover {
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

    #cdcm-reset-status {
        margin-bottom: 1;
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
        Binding("o", "open_trace", "Open trace"),
        # Trace transport. Priority so tables/buttons don't swallow the keys;
        # check_action lets them fall through outside trace mode.
        Binding("space", "play_pause", "Play/pause", priority=True),
        Binding("left", "step(-1)", priority=True, show=False),
        Binding("right", "step(1)", priority=True, show=False),
        Binding("shift+left", "step(-10)", priority=True, show=False),
        Binding("shift+right", "step(10)", priority=True, show=False),
        Binding("home", "seek_edge('start')", priority=True, show=False),
        Binding("end", "seek_edge('end')", priority=True, show=False),
        Binding("minus", "speed(-1)", show=False),
        Binding("plus,equals_sign", "speed(1)", show=False),
        Binding("f", "jump_event(1)", show=False),
        Binding("F,shift+f", "jump_event(-1)", show=False),
    ]

    _TRACE_ACTIONS = frozenset(
        {"play_pause", "step", "seek_edge", "speed", "jump_event"}
    )

    def __init__(
        self,
        dbc_path: str | None = None,
        trc_path: str | None = None,
        tty_baudrate: int = 2_000_000,
        interface: str = "auto",
        port: str | None = None,
        elm_baudrate: int = ELM327_DEFAULT_BAUD,
        trace_dir: str | None = None,
    ):
        super().__init__()
        self.dbc_path = dbc_path
        self.trc_path = trc_path
        # Folder to open the trace picker in at startup (think-diag <dir>).
        self.trace_dir = trace_dir
        # Last finished recording, offered for replay in the Live Data view.
        self._last_recording: Path | None = None
        self.tty_baudrate = tty_baudrate
        self.interface = interface
        self.port = port
        self.elm_baudrate = elm_baudrate
        self.db = None
        self.bus = None
        # Describes the open adapter (see can.connect_bus) or None.
        self._bus_info: dict[str, str] | None = None
        self._bus_error: str = ""
        self._connect_lock = asyncio.Lock()
        # Frame IDs the ELM327 hardware filter currently passes (None = all).
        self._adapter_filter: set[int] | None = None
        # Bumped on every view change so slow connects can detect they
        # were superseded by another button press.
        self._view_gen = 0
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
        # CDCM reset sequence: None, "cdcm" (0x776 sent, waiting for 0x77E),
        # "bms" (0x61E sent, waiting for 0x61F), "done" or "failed".
        self._cdcm_reset_stage: str | None = None
        self._cdcm_reset_attempt = 0  # invalidates timeouts of earlier attempts
        # Trace-file mode: parsed messages kept for the live-replay view.
        self._trc_messages: list[TrcMessage] = []
        self._trc_mode: bool = trc_path is not None
        # Seekable trace state. The cursor is shared by every view: tables,
        # gauges and BMS status show the car as of _cursor_s, the replay log
        # streams frames as it advances, and graphs mark it.
        self._timeline: TraceTimeline | None = None
        self._trace_events: list[TraceEvent] = []
        self._cursor_s: float = 0.0
        self._cursor_count: int = 0  # frames at or before _cursor_s
        self._playing: bool = False
        self._speed_idx: int = REPLAY_SPEEDS.index(1.0)
        self._play_timer = None
        self._last_tick: float = 0.0
        # Live recording: TrcWriter when active, None when idle.
        self._trc_writer: TrcWriter | None = None
        self._trc_writer_path: Path | None = None
        # Charge / Discharge graph state.
        self._graph_mode: bool = False
        self._graph_window_s: float = 60.0
        self._graph_history: dict[str, SignalHistory] = {}
        # Trace-mode chart bins keyed by (signal, window, width, samples).
        self._bin_cache: dict[tuple, list] = {}
        # Frame freshness for stale gauges: live receive times, and per-ID
        # trace timestamps built lazily from the loaded timeline.
        self._frame_seen: dict[int, float] = {}
        self._fid_times: dict[int, list[float]] = {}
        self._fid_times_for: TraceTimeline | None = None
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
                yield Button("LOAD TRACE", id="btn-trace")
                yield Static("", classes="td-gap")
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
            with Vertical(id="content-col"):
                with Vertical(id="content"):
                    if self._trc_mode:
                        welcome = (
                            THINK_LOGO
                            + f"\n\nTrace file: [bold]{Path(self.trc_path).name}[/]"
                            + "\n\nSelect a view from the sidebar."
                        )
                    else:
                        welcome = THINK_LOGO + "\n\nSelect a view from the sidebar."
                    welcome += (
                        "\n[dim]Press [bold]O[/] or LOAD TRACE to open a .trc file.[/]"
                    )
                    yield Static(welcome, id="welcome")
                yield TimelineBar(id="trace-bar")

        # Bottom frame: elbow + full-width bar
        with Vertical(id="td-footer"):
            with Horizontal(id="td-elbow-bottom"):
                yield Static("", id="td-cap-bottom")
                yield Static(
                    "[#3b4354]\u256d\u2501\u2501[/]  [O] OPEN TRACE   [Q] QUIT",
                    id="td-status",
                )
            yield Static("", id="td-bar-bottom")

    async def on_mount(self) -> None:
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
            if not await self._load_trace(Path(self.trc_path)):
                self._exit_trace_mode()
        elif self.trace_dir:
            self.action_open_trace(Path(self.trace_dir))

    # ── helpers ───────────────────────────────────────────────────────────

    async def _clear_content(self) -> Vertical:
        """Remove all children from the content area and stop the refresh timer."""
        if self._refresh_timer is not None:
            self._refresh_timer.stop()
            self._refresh_timer = None
        self._view_gen += 1
        content = self.query_one("#content", Vertical)
        await content.remove_children()
        return content

    # ── trace loading ─────────────────────────────────────────────────────

    def _event_watch(self) -> dict[int, list[str]]:
        """Signals whose onset counts as a fault event (as the Errors view)."""
        watch = {fid: list(sigs) for fid, sigs in self._fault_map.items()}
        edl = watch.setdefault(EDL_DATA00_ID, [])
        for sig in ("BMS_Contactor_Conditions_Code", "BMS_Highest_Err_Reason"):
            if sig not in edl:
                edl.append(sig)
        return watch

    def _build_timeline(
        self, path: Path
    ) -> tuple[TraceTimeline, list[TraceEvent]]:
        """Parse, decode and index a trace. Blocking — run off the UI thread."""
        timeline = TraceTimeline(parse_trc_file(path), self.db)
        return timeline, timeline.find_events(self._event_watch())

    async def _load_trace(self, path: Path) -> bool:
        """Load ``path`` and switch into trace mode. False (and a toast) on failure."""
        try:
            timeline, events = await asyncio.to_thread(self._build_timeline, path)
        except Exception as exc:
            self.notify(f"Could not load {path.name}: {exc}", severity="error")
            return False
        if not len(timeline):
            self.notify(f"{path.name} contains no CAN frames.", severity="error")
            return False
        self._enter_trace_mode(path, timeline, events)
        add_recent_trace(path)
        return True

    def _enter_trace_mode(
        self, path: Path, timeline: TraceTimeline, events: list[TraceEvent]
    ) -> None:
        self._pause()
        self._stop_can()
        self._stop_recording()
        self._disconnect_bus()
        self.trc_path = str(path)
        self._trc_mode = True
        self._timeline = timeline
        self._trace_events = events
        self._trc_messages = timeline.messages
        self._graph_history.clear()
        # Default the graph window to the smallest preset that fits the
        # entire trace, so opening Charge/Discharge shows everything.
        presets = (30, 60, 300, 900, 1800, 3600, 10800, 21600)
        fit = next((p for p in presets if p >= timeline.duration), presets[-1])
        self._graph_window_s = float(fit)
        self._perf_graph_window_s = float(fit)
        # Start at the end: views show the final state, as before.
        self._set_cursor(timeline.end)
        self._update_title()
        self.query_one("#trace-bar", TimelineBar).add_class("visible")

    def _exit_trace_mode(self) -> None:
        """Leave trace mode so views talk to the CAN adapter again."""
        self._pause()
        self._stop_can()
        self.trc_path = None
        self._trc_mode = False
        self._timeline = None
        self._trace_events = []
        self._trc_messages = []
        self._cursor_s = 0.0
        self._cursor_count = 0
        with self._lock:
            self.latest_values = {}
        self._graph_history.clear()
        self._update_title()
        self.query_one("#trace-bar", TimelineBar).remove_class("visible")

    def _update_title(self) -> None:
        try:
            title = self.query_one("#td-title", Static)
        except Exception:
            return
        if self._trc_mode and self.trc_path:
            title.update(
                f"THINK-DIAG  \u2014  TRACE: {Path(self.trc_path).name}"
                f"  ({len(self._trc_messages)} frames)"
            )
        else:
            title.update(
                "[#3b4354]\u2570\u2501\u2501[/]  "
                "THINK-DIAG  \u2014  FORD THINK CITY DIAGNOSTICS"
            )

    def action_open_trace(self, folder: Path | None = None) -> None:
        """Open the trace picker, in ``folder`` only if given."""
        current = Path(self.trc_path) if self.trc_path else None
        recent = load_recent_traces()
        if folder is not None:
            dirs = default_trace_dirs([folder])[:1]
        else:
            extra = [current.parent] if current else []
            extra += [p.parent for p in recent]
            dirs = default_trace_dirs(extra)
        self.push_screen(
            TracePickerScreen(dirs, current, recent),
            self._on_trace_picked,
        )

    async def _on_trace_picked(self, result: Path | str | None) -> None:
        if result is None:
            return
        if result == LIVE_CAN:
            if self._trc_mode:
                self._exit_trace_mode()
            await self._show_connectivity()
            return
        path = Path(result)
        self.notify(f"Loading {path.name}\u2026", timeout=2)
        if await self._load_trace(path):
            await self._show_connectivity()

    # ── trace playback / timeline cursor ──────────────────────────────────

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # Transport keys only act on the main screen in trace mode; otherwise
        # they fall through to the focused widget (e.g. the picker's Input).
        if action in self._TRACE_ACTIONS:
            return self._timeline is not None and len(self.screen_stack) == 1
        return True

    def _set_cursor(self, t: float, *, stream: bool = False) -> None:
        """Move the timeline cursor to trace time ``t`` (seconds).

        ``stream`` is used by playback: frames between the old and new
        position are folded into latest_values and appended to the replay
        log.  Otherwise (a seek) the state is rebuilt and views refresh now.
        """
        tl = self._timeline
        if tl is None:
            return
        t = max(tl.start, min(tl.end, t))
        old, new = self._cursor_count, tl.count_at(t)
        live = self._active_view == "live"
        if stream and new >= old:
            with self._lock:
                tl.apply(self.latest_values, old, new)
            if live:
                self._stream_frames(old, new)
        else:
            snapshot = tl.state_at(new)
            with self._lock:
                self.latest_values = snapshot
            if live:
                self._reset_live_log(new)
        self._cursor_s = t
        self._cursor_count = new
        self._update_trace_bar()
        if not stream:
            self._refresh_active_view()

    def _update_trace_bar(self) -> None:
        tl = self._timeline
        if tl is None:
            return
        try:
            bar = self.query_one("#trace-bar", TimelineBar)
        except Exception:
            return
        bar.set_state(
            playing=self._playing,
            speed=REPLAY_SPEEDS[self._speed_idx],
            pos_s=self._cursor_s - tl.start,
            duration_s=tl.duration,
            frame=self._cursor_count,
            frames=len(tl),
            events=len(self._trace_events),
        )

    def _refresh_active_view(self) -> None:
        """Redraw the current view immediately (after a seek)."""
        view = self._active_view
        if view in ("dashboard", "errors", "warnings"):
            self._refresh_table()
        elif view == "bms_status":
            self._refresh_bms_status()
        elif view == "performance":
            self._refresh_performance()
        elif view == "charge_discharge":
            self._refresh_charge_discharge()

    def _format_trace_frame(self, i: int) -> str | None:
        tl = self._timeline
        decoded = tl.decoded[i] if tl is not None else None
        if decoded is None:
            return None
        msg = tl.messages[i]
        name, signals = decoded
        return self._format_decoded_msg(
            msg.can_id, msg.data, name, signals, time_ms=msg.time_ms
        )

    def _stream_frames(self, lo: int, hi: int) -> None:
        """Append frames [lo, hi) to the replay log, capped per tick."""
        if hi - lo > REPLAY_LOG_MAX_PER_TICK:
            skipped = hi - lo - REPLAY_LOG_MAX_PER_TICK
            self._log_write(f"[dim]\u2026 {skipped:,} frames skipped at this speed \u2026[/]")
            lo = hi - REPLAY_LOG_MAX_PER_TICK
        for i in range(lo, hi):
            text = self._format_trace_frame(i)
            if text is not None:
                self._log_write(text)

    def _reset_live_log(self, count: int) -> None:
        """After a seek: clear the replay log and show the frames leading up."""
        try:
            log = self.query_one("#live-log", RichLog)
        except Exception:
            return
        log.clear()
        tl = self._timeline
        lo = max(0, count - REPLAY_LOG_BACKLOG)
        for i in range(lo, count):
            text = self._format_trace_frame(i)
            if text is not None:
                log.write(text)
        pos = format_trace_time(self._cursor_s - tl.start) if tl else ""
        log.write(f"[bold #cc8855]\u2500\u2500 {pos} \u2500\u2500[/]")

    def _play(self) -> None:
        tl = self._timeline
        if tl is None or self._playing:
            return
        if self._cursor_count >= len(tl):
            self._set_cursor(tl.start)
        self._playing = True
        self._last_tick = time.monotonic()
        self._play_timer = self.set_interval(REPLAY_TICK_S, self._playback_tick)
        self._update_trace_bar()

    def _pause(self) -> None:
        if self._play_timer is not None:
            self._play_timer.stop()
            self._play_timer = None
        if self._playing:
            self._playing = False
            self._update_trace_bar()

    def _playback_tick(self) -> None:
        tl = self._timeline
        if tl is None or not self._playing:
            return
        now = time.monotonic()
        dt, self._last_tick = now - self._last_tick, now
        self._set_cursor(
            self._cursor_s + dt * REPLAY_SPEEDS[self._speed_idx], stream=True
        )
        if self._cursor_count >= len(tl):
            self._pause()
            if self._active_view == "live":
                self._log_write(
                    f"\n[bold green]Replay complete \u2014 {len(tl):,} frames.[/]"
                )

    def action_play_pause(self) -> None:
        if self._playing:
            self._pause()
        else:
            self._play()

    def action_step(self, seconds: float) -> None:
        self._set_cursor(self._cursor_s + seconds)

    def action_seek_edge(self, edge: str) -> None:
        tl = self._timeline
        if tl is not None:
            self._set_cursor(tl.start if edge == "start" else tl.end)

    def action_speed(self, delta: int) -> None:
        self._speed_idx = max(0, min(len(REPLAY_SPEEDS) - 1, self._speed_idx + delta))
        self._update_trace_bar()

    def action_jump_event(self, direction: int) -> None:
        """Seek to the next (1) or previous (-1) fault onset."""
        tl = self._timeline
        if tl is None:
            return
        eps = 1e-6
        if direction > 0:
            hits = [e for e in self._trace_events if e.time_s > self._cursor_s + eps]
            target = hits[0].time_s if hits else None
        else:
            hits = [e for e in self._trace_events if e.time_s < self._cursor_s - eps]
            target = hits[-1].time_s if hits else None
        if target is None:
            where = "later" if direction > 0 else "earlier"
            self.notify(f"No {where} fault events in this trace.", timeout=3)
            return
        self._pause()
        self._set_cursor(target)
        same = [e.text for e in self._trace_events if e.time_s == target]
        extra = f"\n+{len(same) - 4} more" if len(same) > 4 else ""
        self.notify(
            "\n".join(same[:4]) + extra,
            title=f"Fault at {format_trace_time(target - tl.start)}",
            severity="warning",
        )

    def on_timeline_bar_seek(self, message: TimelineBar.Seek) -> None:
        tl = self._timeline
        if tl is not None:
            self._set_cursor(tl.start + message.fraction * tl.duration)

    def _ensure_bus(self) -> bool:
        """Connect to a CAN adapter if not already connected.

        Prefers a CANable on USB; falls back to a paired ELM327 Bluetooth
        adapter (see can.connect_bus).  Blocking — opening a Bluetooth
        adapter can take several seconds, so views go via _require_bus.
        """
        if self.bus is not None:
            return True
        try:
            self.bus, self._bus_info = connect_bus(
                self.interface,
                self.port,
                tty_baudrate=self.tty_baudrate,
                elm_baudrate=self.elm_baudrate,
            )
        except Exception as exc:
            self._bus_error = str(exc)
            return False
        self._bus_error = ""
        self._adapter_filter = None
        return True

    async def _require_bus(
        self, content: Vertical, filter_ids: set[int] | None = None
    ) -> bool:
        """Connect (off the UI thread) and narrow the adapter's frame filter.

        Mounts an error into ``content`` on failure.  Returns True when the
        calling view should carry on rendering — False if no adapter could be
        opened or another view was selected while connecting.
        """
        gen = self._view_gen
        notice = None
        if self.bus is None:
            notice = Static("[dim]Connecting to CAN adapter…[/]")
            await content.mount(notice)
        async with self._connect_lock:
            ok = await asyncio.to_thread(self._ensure_bus)
            if ok and isinstance(self.bus, Elm327Bus):
                wanted = set(filter_ids) if filter_ids else None
                if wanted != self._adapter_filter:
                    try:
                        await asyncio.to_thread(self.bus.set_filter, wanted)
                        self._adapter_filter = wanted
                    except Exception as exc:
                        self._bus_error = f"ELM327 filter setup failed: {exc}"
                        ok = False
        if gen != self._view_gen:
            return False
        if notice is not None:
            await notice.remove()
        if not ok:
            await content.mount(
                Static(
                    "[bold red]No CAN adapter.[/] "
                    f"{self._bus_error}\n\n"
                    "Connect a CANable USB adapter or pair an ELM327 "
                    "Bluetooth adapter and try again."
                )
            )
        return ok

    def _disconnect_bus(self) -> None:
        """Shut down the CAN bus and clear cached data."""
        if self.bus is not None:
            try:
                self.bus.shutdown()
            except Exception:
                pass
            self.bus = None
        self._bus_info = None
        self._adapter_filter = None
        self.latest_values.clear()
        self._frame_seen.clear()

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
        if btn == "btn-cdcm-reset":
            self._start_cdcm_reset()
            return

        # Recording toggle in the Live Data view — keeps the CAN reader
        # running so the recording starts/stops without dropping frames.
        if btn == "live-record":
            self._toggle_recording()
            return
        if btn == "live-replay" and self._last_recording is not None:
            self._stop_can()
            await self._on_trace_picked(self._last_recording)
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

        if btn == "btn-trace":
            self.action_open_trace()
            return

        self._stop_can()

        if btn == "btn-conn":
            # In trace mode latest_values holds the trace state — keep it.
            if not self._trc_mode:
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
            await self._show_cdcm()

    # ── connectivity view ─────────────────────────────────────────────────

    async def _show_connectivity(self) -> None:
        self._active_view = "conn"
        content = await self._clear_content()

        if self._trc_mode:
            trc = Path(self.trc_path)
            tl = self._timeline
            unique_ids = {m.can_id for m in self._trc_messages}
            decoded_ids = {
                m.can_id for m, d in zip(tl.messages, tl.decoded) if d is not None
            } if tl else set()
            try:
                size = f"{trc.stat().st_size / 1024:.1f} KB"
            except OSError:
                size = "?"
            lines = [
                "[bold green]Trace File Loaded[/]\n",
                f"  File:            {trc.name}",
                f"  Folder:          {trc.parent}",
                f"  Size:            {size}",
                f"  Total frames:    {len(self._trc_messages)}",
                f"  Unique CAN IDs:  {len(unique_ids)}",
                f"  Decoded IDs:     {len(decoded_ids)}",
            ]
            if tl:
                lines.append(f"  Time span:       {tl.duration:.1f} s")
                lines.append(f"  Fault events:    {len(self._trace_events)}")
            lines.append(
                "\n[dim]Every view shows the car as of the timeline cursor "
                "below.\nSpace plays the trace, \u2190/\u2192 step, "
                "f jumps to the next fault onset, o opens another trace.[/]"
            )
            if self._trace_events and tl:
                lines.append("\n[bold]Fault onsets[/]")
                for ev in self._trace_events[:12]:
                    lines.append(
                        f"  [#ffcc44]{format_trace_time(ev.time_s - tl.start):>8}[/]  {ev.text}"
                    )
                if len(self._trace_events) > 12:
                    lines.append(f"  [dim]\u2026 {len(self._trace_events) - 12} more[/]")
            text = "\n".join(lines)
            await content.mount(
                Static("[bold]Trace File Info[/]\n", classes="view-title")
            )
        else:
            await content.mount(
                Static("[bold]Connectivity Test[/]\n", classes="view-title")
            )
            gen = self._view_gen
            notice = Static("[dim]Connecting to CAN adapter\u2026[/]")
            await content.mount(notice)
            async with self._connect_lock:
                ok = await asyncio.to_thread(self._ensure_bus)
                voltage = ""
                if ok and isinstance(self.bus, Elm327Bus):
                    try:
                        voltage = await asyncio.to_thread(self.bus.read_voltage)
                    except Exception:
                        pass
            if gen != self._view_gen:
                return
            await notice.remove()
            text = self._connectivity_text(ok, voltage)

        await content.mount(Static(text))

    def _connectivity_text(self, connected: bool, voltage: str = "") -> str:
        """Describe the open adapter, or what was searched for on failure."""
        info = self._bus_info or {}
        if connected and info.get("kind") == "elm327":
            lines = [
                "[bold green]ELM327 Adapter Connected[/]\n",
                f"  Port:         {info['port']}",
                f"  Adapter:      {info.get('description', '')}",
                f"  Firmware:     {info.get('version', '')}",
            ]
            if voltage:
                lines.append(f"  Battery:      {voltage}")
            lines.append(
                "\n[dim]Bluetooth ELM327 links are slow: views filter the bus "
                "to the frames they need.[/]"
            )
            return "\n".join(lines)
        if connected and info.get("kind") == "sim":
            return (
                "[bold green]Simulated Car Connected[/]\n\n"
                "  CDCM: original firmware in the PIC18 emulator (cdcm/), "
                "PTC HV-missing fault latched\n"
                "  BMS:  model — PTC Heater Fault while the CDCM terminates fuel, "
                "reset via 0x61E\n\n"
                "[dim]Open CDCM to try the reset sequence.[/]"
            )
        if connected:
            return "\n".join([
                "[bold green]CANable Device Connected[/]\n",
                f"  Port:         {info.get('port', '')}",
                f"  VID:PID:      {info.get('vid', '')}:{info.get('pid', '')}",
                f"  Manufacturer: {info.get('manufacturer', '')}",
                f"  Product:      {info.get('product', '')}",
            ])

        lines = [f"[bold red]No CAN adapter connected.[/]\n\n  {self._bus_error}\n"]
        elm_ports = find_elm327_ports()
        if elm_ports:
            lines.append("  ELM327 Bluetooth ports seen:")
            lines += [f"    {p['port']}  ({p['description']})" for p in elm_ports]
            lines.append("")
        lines.append(
            "Connect a CANable USB-CAN adapter, or pair an ELM327 Bluetooth\n"
            "adapter in your system settings, then press the button again.\n"
            "Use --port to pick an adapter that is not detected automatically."
        )
        return "\n".join(lines)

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
                RichLog(id="live-log", highlight=True, markup=True, max_lines=5000)
            )
            # Replay follows the shared cursor: rewind if it's parked at the
            # end, show the frames leading up to it, then play.
            tl = self._timeline
            if tl is not None and self._cursor_count >= len(tl):
                self._set_cursor(tl.start)
            else:
                self._reset_live_log(self._cursor_count)
            self._play()
            return

        if not await self._require_bus(content):
            return

        await content.mount(
            Static("[bold]Live Data — All Messages[/]\n", classes="view-title")
        )
        if isinstance(self.bus, Elm327Bus):
            await content.mount(
                Static(
                    "[dim]ELM327: an unfiltered bus overruns the adapter, so "
                    "some frames will be dropped. Filtered views are complete.[/]"
                )
            )
        record_label = (
            "STOP RECORDING" if self._trc_writer is not None else "RECORD .TRC"
        )
        replay = Button("REPLAY RECORDING", id="live-replay")
        replay.display = self._last_recording is not None
        await content.mount(
            Horizontal(
                Button(record_label, id="live-record"), replay, id="live-record-row"
            )
        )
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
                self._frame_seen[frame.arbitration_id] = time.monotonic()

            text = self._format_decoded_msg(
                frame.arbitration_id, frame.data, name, decoded,
            )
            self.call_from_thread(self._log_write, text)

    def _stop_recording(self) -> None:
        """Close the active .trc recording, if any."""
        if self._trc_writer is not None:
            try:
                self._trc_writer.close()
            except Exception:
                pass
        self._trc_writer = None
        self._trc_writer_path = None

    def _toggle_recording(self) -> None:
        """Start or stop a .trc recording from the Live Data view."""
        if self._trc_writer is not None:
            path = self._trc_writer_path
            count = self._trc_writer.msg_count
            self._stop_recording()
            if count:
                self._last_recording = path
                try:
                    self.query_one("#live-replay", Button).display = True
                except Exception:
                    pass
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
                    + (" [dim]REPLAY RECORDING opens it.[/]" if count else "")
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

        if view_type == "errors":
            adapter_ids = set(self._fault_map)
        elif view_type == "warnings":
            adapter_ids = set(self._warning_map)
        else:
            adapter_ids = filter_ids
        if not self._trc_mode and not await self._require_bus(content, adapter_ids):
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
            # latest_values follows the timeline cursor; keep redrawing so
            # playback shows up.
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
            self._check_cdcm_reset_reply(frame.arbitration_id, bytes(frame.data))

            result = decode_message(self.db, frame.arbitration_id, frame.data)
            if result is None:
                continue
            name, decoded = result
            with self._lock:
                self.latest_values[frame.arbitration_id] = (name, decoded)
                self._frame_seen[frame.arbitration_id] = time.monotonic()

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
        """Append one sample per graphable signal to its history."""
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
                    hist = SignalHistory(maxlen=20000)
                    self._graph_history[key] = hist
                # Throttle slightly so duplicate ticks don't spam history.
                if not hist or hist.times[-1] < ts - 0.25:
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
                    hist = SignalHistory()
                    self._graph_history[key] = hist
                hist.append((ts, float(val)))
        for key, hist in self._graph_history.items():
            if int(key.split(":", 1)[0]) in frame_ids:
                hist.ensure_sorted()
        self._bin_cache.clear()

    def _trace_chart_range(self, window: float) -> tuple[float, float]:
        """Chart span in trace time: from the trace start when the whole
        trace fits, otherwise centred on the cursor and clamped to the trace.
        """
        tl = self._timeline
        if window >= tl.duration:
            t_start = tl.start
        else:
            t_start = self._cursor_s - window / 2
            t_start = max(tl.start, min(tl.end - window, t_start))
        return t_start, t_start + window

    def _format_window(self, window_s: float | None = None) -> str:
        s = self._graph_window_s if window_s is None else window_s
        if s < 60:
            return f"{int(s)}s"
        if s < 3600:
            return f"{int(s / 60)}m"
        return f"{int(s / 3600)}h"

    _CHART_WIDTH = 60          # plot size used when the widget size is unknown
    _CHART_HEIGHT = 13         # (H - 1) divisible by 4 so ticks sit on rows
    _CHART_MIN_WIDTH = 30
    _CHART_MAX_WIDTH = 400
    _CHART_MIN_HEIGHT = 9
    _CHART_LABEL_W = 8         # one Y-axis label column
    _CHART_LEGEND_W = 34       # legend column to the right of the plot
    _CHART_CHROME_ROWS = 6     # title bar, blank, units, frame top/bottom, x axis
    _CHART_FRAME = "#cc8855"
    _CHART_GRID = "#1f2530"
    _CHART_AXIS = "#aabbcc"
    _CHART_CURSOR = "#ccddef"
    _CHART_PALETTE = (
        "#ffcc44",  # amber
        "#5bb4e5",  # cyan
        "#ee6644",  # red-orange
        "#88cc66",  # green
        "#cc88cc",  # magenta
        "#aabbcc",  # blue-gray
    )

    def _chart_plot_size(
        self, n_signals: int, width: int | None, height: int | None
    ) -> tuple[int, int]:
        """Plot area (W, H) in cells that fits a widget of width x height.

        Width subtracts the Y-axis label columns, the frame and the legend.
        H is snapped so the five ticks fall exactly on rows 0, ¼ … H-1.
        """
        n_left = max(1, n_signals - 1)
        right = self._CHART_LABEL_W if n_signals >= 2 else 0
        if width:
            W = (
                width - self._CHART_LABEL_W * n_left - 2 - right
                - 3 - self._CHART_LEGEND_W
            )
            W = max(self._CHART_MIN_WIDTH, min(self._CHART_MAX_WIDTH, W))
        else:
            W = self._CHART_WIDTH
        if height:
            H = max(self._CHART_MIN_HEIGHT, height - self._CHART_CHROME_ROWS)
            H -= (H - 1) % 4
        else:
            H = self._CHART_HEIGHT
        return W, H

    def _history_for(self, key: str) -> SignalHistory | None:
        hist = self._graph_history.get(key)
        if hist is None or isinstance(hist, SignalHistory):
            return hist
        # Accept any iterable of (t, v) pairs (e.g. tests seeding a deque).
        hist = SignalHistory.from_pairs(hist)
        self._graph_history[key] = hist
        return hist

    def _chart_bins(
        self, key: str, hist: SignalHistory, t_start: float, t_end: float, n: int
    ) -> list:
        """Per-column (mean, min, max) bins; cached in trace mode, where the
        history is static and only the window moves."""
        if not self._trc_mode:
            return bin_series(hist.times, hist.values, t_start, t_end, n)
        ck = (key, t_start, t_end, n, len(hist))
        bins = self._bin_cache.get(ck)
        if bins is None:
            if len(self._bin_cache) > 256:
                self._bin_cache.clear()
            bins = bin_series(hist.times, hist.values, t_start, t_end, n)
            self._bin_cache[ck] = bins
        return bins

    def _render_chart(
        self,
        graphable: list[tuple[int, str, str]],
        selected_signals: set[str],
        window_s: float,
        *,
        title: str = "POWER STATUS",
        width: int | None = None,
        height: int | None = None,
    ) -> str:
        """Render an LCARS-style multi-signal time-series chart.

        Each selected signal gets its own round-number Y axis and is drawn as
        a line of per-column means over a shaded min..max band, so short
        spikes stay visible at long windows. The plot fills ``width`` x
        ``height`` cells when given (the widget's content size).
        """
        if not selected_signals:
            return (
                "[dim]No signals selected. "
                "Click a signal button above to plot it.[/]"
            )

        window = window_s
        # Live: the window ends now. Trace: it's placed around the timeline
        # cursor, which is drawn as a marker column.
        cursor = None
        if self._trc_mode and self._timeline is not None:
            t_start, t_end = self._trace_chart_range(window)
            cursor = self._cursor_s
        else:
            t_end = time.monotonic()
            t_start = t_end - window
        FRAME = self._CHART_FRAME
        GRID = self._CHART_GRID
        AXIS = self._CHART_AXIS
        PALETTE = self._CHART_PALETTE
        LABEL_W = self._CHART_LABEL_W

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

        W, H = self._chart_plot_size(len(selected), width, height)
        bin_size = window / W

        # Per-signal bins, stats and axis.
        sig_data: list[dict] = []
        for i, (fid, sig, unit) in enumerate(selected):
            color = PALETTE[i % len(PALETTE)]
            try:
                msg_name = self.db.get_message_by_frame_id(fid).name
            except (KeyError, AttributeError):
                msg_name = f"0x{fid:X}"
            key = f"{fid}:{sig}"
            hist = self._history_for(key)
            bins = self._chart_bins(key, hist, t_start, t_end, W) if hist else []
            present = [b for b in bins if b is not None]
            d = {
                "color": color, "msg_name": msg_name, "sig": sig, "unit": unit,
                "bins": bins, "vmin": None, "vmax": None, "cur": None,
            }
            if present:
                d["vmin"] = min(b[1] for b in present)
                d["vmax"] = max(b[2] for b in present)
                ref = t_end if cursor is None else min(cursor, t_end)
                d["cur"] = hist.value_at(ref, not_before=t_start)
                lo, hi, step = nice_axis(d["vmin"], d["vmax"])
                d["lo"], d["hi"], d["step"] = lo, hi, step
            sig_data.append(d)

        def to_row(d: dict, v: float) -> int:
            row = int(round((d["hi"] - v) / (d["hi"] - d["lo"]) * (H - 1)))
            return max(0, min(H - 1, row))

        # Plot grid: each cell is (char, fg_color or None).
        grid: list[list[tuple[str, str | None]]] = [
            [(" ", None) for _ in range(W)] for _ in range(H)
        ]
        # Background grid at the tick rows and quartile columns, drawn first
        # so data overwrites it.
        NUM_TICKS = 5
        tick_rows = [i * (H - 1) // (NUM_TICKS - 1) for i in range(NUM_TICKS)]
        grid_rows = set(tick_rows)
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

        cursor_col = None
        if cursor is not None and t_start <= cursor <= t_end:
            cursor_col = min(W - 1, int((cursor - t_start) / bin_size))
            for r in range(H):
                grid[r][cursor_col] = ("┃", self._CHART_CURSOR)

        # Min..max envelope per column, under every signal's line.
        for d in sig_data:
            if d["vmin"] is None:
                continue
            shade = dim_color(d["color"], 0.4)
            for col, b in enumerate(d["bins"]):
                if b is None:
                    continue
                r_hi, r_lo = to_row(d, b[2]), to_row(d, b[1])
                if r_lo > r_hi:
                    for rr in range(r_hi, r_lo + 1):
                        grid[rr][col] = ("░", shade)

        # Mean line per signal.
        for d in sig_data:
            if d["vmin"] is None:
                continue
            col_rows: list[int | None] = [
                None if b is None else to_row(d, b[0]) for b in d["bins"]
            ]
            # Forward-fill empty columns so the line stays continuous, but
            # not past the last sample (a trace that ends mid-window).
            last_col = max(i for i, r in enumerate(col_rows) if r is not None)
            last = None
            for col in range(last_col + 1):
                if col_rows[col] is None and last is not None:
                    col_rows[col] = last
                elif col_rows[col] is not None:
                    last = col_rows[col]

            # Dot at each column, vertical connector on jumps.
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

        plot_lines: list[str] = []
        for r in range(H):
            buf = []
            for c in range(W):
                ch, color = grid[r][c]
                buf.append(f"[{color}]{ch}[/]" if color else ch)
            plot_lines.append("".join(buf))

        # Y-axis layout: signal[0] → innermost left axis, signal[1] → right
        # axis, signal[2..] → stacked outward on the left. Each axis has its
        # own round-number ticks, colour-matched to its signal.
        right_axis = sig_data[1] if len(sig_data) >= 2 else None
        left_axes: list[dict] = sig_data[:1] + sig_data[2:]

        def _axis_labels(d: dict) -> dict[int, str]:
            if d["vmin"] is None:
                return {}
            decimals = tick_decimals(d["step"])
            labels: dict[int, str] = {}
            for i, r in enumerate(tick_rows):
                val = d["hi"] - i * d["step"]
                labels[r] = f"{val:>{LABEL_W}.{decimals}f}"[-LABEL_W:]
            return labels

        left_axis_labels = [_axis_labels(d) for d in left_axes]
        right_axis_labels = _axis_labels(right_axis) if right_axis else {}

        n_left = len(left_axes)
        LEFT_W = LABEL_W * max(n_left, 1)
        RIGHT_W = LABEL_W if right_axis else 0

        # Legend: name, message, current value and the actual window range.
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
            if d["cur"] is not None and d["vmin"] is not None:
                unit_str = f" {d['unit']}" if d["unit"] else ""
                legend.append(
                    f"   [bold {d['color']}]{d['cur']:>9.2f}[/]{unit_str}"
                )
                legend.append(
                    f"   [dim]{d['vmin']:.2f} .. {d['vmax']:.2f}[/]"
                )
            elif d["vmin"] is not None:
                legend.append("   [dim]-- at cursor[/]")
                legend.append(
                    f"   [dim]{d['vmin']:.2f} .. {d['vmax']:.2f}[/]"
                )
            else:
                legend.append("   [dim]no data[/]")
            legend.append("")
        legend.append(f"[bold {FRAME}]WINDOW[/]")
        legend.append(f"   [bold]{self._format_window(window)}[/]")
        legend.append(f"   [dim]░ min..max[/]")

        # Compose.
        out: list[str] = []
        left_pad = " " * LEFT_W
        bar_w = LEFT_W + W + 2 + RIGHT_W
        bar_title = f" {title}"
        out.append(f"[bold #1a1c24 on {FRAME}]{bar_title:<{bar_w}}[/]")
        out.append("")

        # Unit row above the frame: each axis shows its unit, color-matched.
        unit_parts: list[str] = []
        for axis_idx in range(n_left - 1, -1, -1):
            d = left_axes[axis_idx]
            u = d["unit"] or ""
            unit_parts.append(f"[bold {d['color']}]{u:>{LABEL_W}}[/]")
        if n_left == 0:
            unit_parts.append(" " * LABEL_W)
        unit_parts.append(" " * (W + 2))
        if right_axis:
            u = right_axis["unit"] or ""
            unit_parts.append(f"[bold {right_axis['color']}]{u:>{LABEL_W}}[/]")
        out.append("".join(unit_parts))

        # Frame top, with a ▼ over the cursor column in trace mode.
        if cursor_col is not None:
            top = (
                f"[{FRAME}]╭{'─' * cursor_col}[/][bold {self._CHART_CURSOR}]▼[/]"
                f"[{FRAME}]{'─' * (W - cursor_col - 1)}╮[/]"
            )
        else:
            top = f"[{FRAME}]╭{'─' * W}╮[/]"
        out.append(f"{left_pad}{top}")

        n_rows = max(H, len(legend))
        for i in range(n_rows):
            legend_part = legend[i] if i < len(legend) else ""
            if i >= H:
                pad_w = LEFT_W + 1 + W + 1 + RIGHT_W
                out.append(f"{' ' * pad_w}   {legend_part}")
                continue
            row_parts: list[str] = []
            for axis_idx in range(n_left - 1, -1, -1):
                d = left_axes[axis_idx]
                labels = left_axis_labels[axis_idx]
                if i in labels:
                    row_parts.append(f"[bold {d['color']}]{labels[i]}[/]")
                else:
                    row_parts.append(" " * LABEL_W)
            if n_left == 0:
                row_parts.append(" " * LABEL_W)
            inner_has_tick = n_left > 0 and i in left_axis_labels[0]
            row_parts.append(f"[{FRAME}]{'┤' if inner_has_tick else '│'}[/]")
            row_parts.append(plot_lines[i])
            outer_has_tick = right_axis is not None and i in right_axis_labels
            row_parts.append(f"[{FRAME}]{'├' if outer_has_tick else '│'}[/]")
            if right_axis:
                if i in right_axis_labels:
                    row_parts.append(
                        f"[bold {right_axis['color']}]{right_axis_labels[i]}[/]"
                    )
                else:
                    row_parts.append(" " * LABEL_W)
            row_parts.append(f"   {legend_part}")
            out.append("".join(row_parts))

        out.append(f"{left_pad}[{FRAME}]╰{'─' * W}╯[/]")

        # X-axis time labels: -window, -half, now (positioned within W+2).
        # Trace mode labels absolute trace time instead.
        if cursor is not None:
            t0 = self._timeline.start
            win_label = format_trace_time(t_start - t0)
            half_label = format_trace_time((t_start + t_end) / 2 - t0)
            right_label = format_trace_time(t_end - t0)
        else:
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
    # Normal-state accents. Amber and red are reserved for warn/crit zones.
    _GAUGE_PALETTE = (
        "#5bb4e5",  # cyan
        "#88cc66",  # green
        "#66cccc",  # teal
        "#cc88cc",  # magenta
        "#99aaff",  # periwinkle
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

    _GAUGE_WARN = "#ffb000"
    _GAUGE_CRIT = "#ff4040"

    def _render_gauge(
        self,
        label: str,
        value: float | None,
        vmin: float,
        vmax: float,
        unit: str,
        *,
        secondary: str = "",
        color: str = "#5bb4e5",
        fmt: str = ".1f",
        zones: list | None = None,
        stale_s: float | None = None,
    ) -> list[str]:
        """Render one half-circle analog gauge drawn in braille dots.

        Returns a list of Rich-markup lines. Every line has visible width
        `_GAUGE_W` so cards can be tiled side-by-side. The needle position
        is interpolated between vmin (left) and vmax (right); vmin > vmax
        gives a reversed scale. ``zones`` tint the scale arc and recolour
        the needle/readout amber or red; ``stale_s`` (seconds since the
        frame was last seen) greys the gauge out.
        """
        W = self._GAUGE_W
        H = self._GAUGE_H
        cx = self._GAUGE_CX
        cy = H - 1
        FRAME = self._GAUGE_FRAME
        DIM = self._GAUGE_DIM
        zone_color = {"warn": self._GAUGE_WARN, "crit": self._GAUGE_CRIT}
        zone_arc = {k: dim_color(c, 0.6) for k, c in zone_color.items()}

        # Pixel geometry: braille cells are 2 px wide and 4 px tall, which is
        # roughly square on a typical terminal font.
        canvas = BrailleCanvas(W, H)
        pcx = cx * 2 + 1.0
        pcy = cy * 4 + 2.0
        Rx = self._GAUGE_RX * 2
        Ry = self._GAUGE_RY * 4

        def pt(frac: float, r: float) -> tuple[float, float]:
            t = math.pi * frac
            return pcx - Rx * r * math.cos(t), pcy - Ry * r * math.sin(t)

        def frac_to_value(frac: float) -> float:
            return vmin + frac * (vmax - vmin)

        frac = None
        if value is not None and vmax != vmin:
            frac = (value - vmin) / (vmax - vmin)
        stale = stale_s is not None and stale_s >= GAUGE_STALE_AFTER_S
        level = gauge_zone_level(value, zones)
        out_of_range = frac is not None and not (0.0 <= frac <= 1.0)
        if out_of_range and level is None:
            level = "warn"
        accent = DIM if stale else zone_color.get(level, color)

        # 1. Scale arc, tinted by zone.
        SAMPLES = 240
        for i in range(SAMPLES):
            f = i / (SAMPLES - 1)
            lvl = gauge_zone_level(frac_to_value(f), zones)
            x, y = pt(f, 1.0)
            canvas.set(x, y, zone_arc.get(lvl, DIM), prio=1)

        # 2. Major ticks (radial strokes) and minor dots.
        NUM_MAJOR = 5
        for i in range(NUM_MAJOR):
            f = i / (NUM_MAJOR - 1)
            canvas.line(*pt(f, 0.88), *pt(f, 1.0), FRAME, prio=3)
        for i in range(NUM_MAJOR - 1):
            f = (i + 0.5) / (NUM_MAJOR - 1)
            canvas.set(*pt(f, 0.94), DIM, prio=0)

        # 3. Progress band from the scale start to the value, and needle.
        if frac is not None:
            fc = max(0.0, min(1.0, frac))
            steps = max(1, int(SAMPLES * fc))
            for i in range(steps + 1):
                f = fc * i / steps
                for r in (0.76, 0.80):
                    canvas.set(*pt(f, r), dim_color(accent, 0.7), prio=2)
            canvas.line(*pt(fc, 0.12), *pt(fc, 0.84), accent, prio=4)

        # 4. Compose the cell grid: braille underneath, text overlays on top.
        text: dict[tuple[int, int], tuple[str, str | None]] = {}

        def put_string(row: int, col: int, txt: str, c: str | None) -> None:
            for i, ch in enumerate(txt):
                if 0 <= row < H and 0 <= col + i < W:
                    text[(row, col + i)] = (ch, c)

        for i in range(NUM_MAJOR):
            f = i / (NUM_MAJOR - 1)
            txt = self._format_tick(frac_to_value(f))
            t = math.pi * f
            col_c = cx - self._GAUGE_RX * 1.2 * math.cos(t)
            row_c = cy - self._GAUGE_RY * 1.2 * math.sin(t)
            put_string(int(round(row_c)), int(round(col_c - (len(txt) - 1) / 2)), txt, FRAME)

        text[(cy, cx)] = ("●", accent) if frac is not None else ("○", DIM)

        body: list[str] = []
        for row in range(H):
            parts: list[str] = []
            for col in range(W):
                cell = text.get((row, col)) or canvas.cell(col, row)
                if cell is None:
                    parts.append(" ")
                    continue
                ch, c = cell
                parts.append(f"[{c}]{ch}[/]" if c else ch)
            body.append("".join(parts))

        # 5. Title, digital readout and secondary line.
        title_color = DIM if stale else FRAME
        title = self._center_visible(f"[bold {title_color}]{label}[/]", W)
        if value is not None:
            readout = f"[bold {accent}]{value:{fmt}}[/] [dim {accent}]{unit}[/]"
            if out_of_range:
                arrow = "◀" if frac < 0 else "▶"
                readout = (
                    f"[bold {accent}]{arrow}[/] {readout}" if frac < 0
                    else f"{readout} [bold {accent}]{arrow}[/]"
                )
            val_line = self._center_visible(readout, W)
        else:
            val_line = self._center_visible(f"[dim]--[/] [dim]{unit}[/]", W)
        if stale:
            secondary = f"NO DATA {int(stale_s)}s"
        if secondary:
            sec_line = self._center_visible(f"[dim]{secondary}[/]", W)
        else:
            sec_line = " " * W

        return [title, *body, val_line, sec_line]

    def _frame_age(self, frame_id: int) -> float | None:
        """Seconds since ``frame_id`` was last seen, or None if never.

        Live: wall-clock since the reader stored it.  Trace: trace time
        between the frame's last occurrence and the timeline cursor.
        """
        if self._trc_mode and self._timeline is not None:
            tl = self._timeline
            if self._fid_times_for is not tl:
                by_fid: dict[int, list[float]] = {}
                for m, t in zip(tl.messages, tl.times):
                    by_fid.setdefault(m.can_id, []).append(t)
                self._fid_times = by_fid
                self._fid_times_for = tl
            times = self._fid_times.get(frame_id)
            if not times:
                return None
            i = bisect_right(times, self._cursor_s) - 1
            return None if i < 0 else self._cursor_s - times[i]
        seen = self._frame_seen.get(frame_id)
        return None if seen is None else time.monotonic() - seen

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

            stale_s = self._frame_age(cfg["frame_id"]) if raw_val is not None else None
            cards.append(
                self._render_gauge(
                    cfg["label"], gauge_val,
                    cfg["vmin"], cfg["vmax"], cfg["unit"],
                    secondary=secondary, color=color,
                    fmt=cfg.get("fmt", ".1f"), zones=cfg.get("zones"),
                    stale_s=stale_s,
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

        if not self._trc_mode and not await self._require_bus(content, PERFORMANCE_IDS):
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
                size = chart.content_size
                chart.update(
                    self._render_chart(
                        self._perf_graphable,
                        self._perf_graph_signals,
                        self._perf_graph_window_s,
                        title="PERFORMANCE",
                        width=size.width or None,
                        height=size.height or None,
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

        if not self._trc_mode and not await self._require_bus(
            content, CHARGE_DISCHARGE_IDS
        ):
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
                size = chart.content_size
                chart.update(
                    self._render_chart(
                        self._graphable,
                        self._graph_signals,
                        self._graph_window_s,
                        width=size.width or None,
                        height=size.height or None,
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

        # Also pass the reset ack so a late 0x61F is still seen.
        if not self._trc_mode and not await self._require_bus(
            content, self._view_filter | {BMS_RESET_ACK_ID}
        ):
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
        self._transmit_bms_reset()

    @work(thread=True, group="bms-reset")
    def _transmit_bms_reset(self) -> None:
        """Send 0x61E off the UI thread — an ELM327 send takes ~1 s."""
        try:
            send_can_frame(
                self.bus, BMS_RESET_ID, BMS_RESET_DATA, response_id=BMS_RESET_ACK_ID
            )
        except Exception:
            self._bms_reset_pending = False
            self.call_from_thread(self._on_bms_reset_failed)

    def _on_bms_reset_failed(self) -> None:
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

    # ── CDCM view and reset ──────────────────────────────────────────────
    #
    # A latched PTCHVMissing in the CDCM makes the BMS open the contactors
    # (PTC Heater Fault, 43/47).  Reset: 0x776 ClearDiagnosticInformation,
    # confirmed by 0x77E 03 54 FF 00, then the BMS reset 0x61E, confirmed by
    # the 0x61F ack.  See cdcm/docs/CDCM_firmware.md.

    async def _show_cdcm(self) -> None:
        self._active_view = "cdcm"
        self._view_filter = CDCM_IDS
        if self._cdcm_reset_stage in ("done", "failed"):
            self._cdcm_reset_stage = None
        content = await self._clear_content()

        # The adapter also passes the BMS codes and both reset replies.
        adapter_ids = CDCM_IDS | {EDL_DATA00_ID, CDCM_DIAG_RESP_ID, BMS_RESET_ACK_ID}
        if not self._trc_mode and not await self._require_bus(content, adapter_ids):
            return

        title = "CDCM"
        if self._trc_mode:
            title += "  [dim](trace)[/]"
        await content.mount(Static(f"[bold]{title}[/]\n", classes="view-title"))
        await content.mount(Static("", id="cdcm-reset-banner"))
        await content.mount(Button("RESET CDCM", id="btn-cdcm-reset"))
        await content.mount(Static("", id="cdcm-reset-status"))
        table = DataTable(id="data-table")
        await content.mount(table)
        _cols = table.add_columns("Message", "Signal", "Value", "Unit")
        self._col_value_key = _cols[2]
        self._dashboard_row_keys = set()

        if self._trc_mode:
            self._refresh_cdcm()
        else:
            self._read_can_bg()
        self._refresh_timer = self.set_interval(0.5, self._refresh_cdcm)

    def _refresh_cdcm(self) -> None:
        """Update the CDCM table and show the reset banner while a fault is active."""
        try:
            table = self.query_one("#data-table", DataTable)
            banner = self.query_one("#cdcm-reset-banner", Static)
            reset_btn = self.query_one("#btn-cdcm-reset", Button)
        except Exception:
            return

        with self._lock:
            snapshot = dict(self.latest_values)
        self._fill_dashboard(table, snapshot)

        reasons = cdcm_fault_reasons(snapshot)
        if reasons and self._cdcm_reset_stage == "done":
            # Fresh frames report the fault again after a completed reset.
            self._cdcm_reset_stage = None
            self._set_cdcm_status(
                "[bold red]The fault came back after the reset.[/] The PTC heater still "
                "reports HV missing. Check the PTC HV fuse, connector and harness, or "
                "the heater, before resetting again."
            )
        if reasons:
            banner.update(
                "CDCM Reset Required\nPTC heater \"HV missing\" fault latched\n"
                + "\n".join(reasons)
            )
            banner.add_class("visible")
            # A trace can't be reset; live, keep the button up while in progress.
            if self._trc_mode:
                reset_btn.remove_class("visible")
            else:
                reset_btn.add_class("visible")
        elif self._cdcm_reset_stage not in CDCM_RESET_BUSY:
            banner.remove_class("visible")
            reset_btn.remove_class("visible")

    def _set_cdcm_status(self, text: str) -> None:
        try:
            self.query_one("#cdcm-reset-status", Static).update(text)
        except Exception:
            pass

    def _set_cdcm_button(self, label: str, *, disabled: bool) -> None:
        try:
            reset_btn = self.query_one("#btn-cdcm-reset", Button)
            reset_btn.label = label
            reset_btn.disabled = disabled
        except Exception:
            pass

    def _start_cdcm_reset(self) -> None:
        """Step 1: send ClearDiagnosticInformation to the CDCM on 0x776."""
        if self.bus is None or self._trc_mode or self._cdcm_reset_stage in CDCM_RESET_BUSY:
            return
        self._cdcm_reset_attempt += 1
        self._cdcm_reset_stage = "cdcm"
        self._set_cdcm_button("CLEARING CDCM LATCH...", disabled=True)
        self._set_cdcm_status(
            f"TX 0x{CDCM_DIAG_REQ_ID:03X} {CDCM_RESET_DATA.hex(' ').upper()}  "
            f"[dim]waiting for confirmation on 0x{CDCM_DIAG_RESP_ID:03X}…[/]"
        )
        self._transmit_cdcm_frame(CDCM_DIAG_REQ_ID, CDCM_RESET_DATA, CDCM_DIAG_RESP_ID)
        self._arm_cdcm_timeout(
            "cdcm",
            f"No reply from the CDCM on 0x{CDCM_DIAG_RESP_ID:03X}. "
            "Is it powered (key in Run, or charging)?",
        )

    @work(thread=True, group="cdcm-reset")
    def _transmit_cdcm_frame(self, frame_id: int, data: bytes, response_id: int) -> None:
        """Send off the UI thread — an ELM327 send takes ~1 s."""
        try:
            send_can_frame(self.bus, frame_id, data, response_id=response_id)
        except Exception as exc:
            self.call_from_thread(
                self._on_cdcm_reset_failed, f"Could not send 0x{frame_id:03X}: {exc}"
            )

    def _arm_cdcm_timeout(self, stage: str, message: str) -> None:
        attempt = self._cdcm_reset_attempt

        def check() -> None:
            if self._cdcm_reset_attempt == attempt and self._cdcm_reset_stage == stage:
                self._on_cdcm_reset_failed(message)

        self.set_timer(CDCM_RESET_TIMEOUT_S, check)

    def _check_cdcm_reset_reply(self, frame_id: int, data: bytes) -> None:
        """Reader thread: pick out the 0x77E and 0x61F replies of a running reset."""
        stage = self._cdcm_reset_stage
        if stage == "cdcm" and frame_id == CDCM_DIAG_RESP_ID:
            ok = parse_cdcm_reset_response(data)
            if ok is not None:
                self._cdcm_reset_stage = "cdcm-reply"
                self.call_from_thread(self._on_cdcm_reset_reply, ok, data)
        elif stage == "bms" and frame_id == BMS_RESET_ACK_ID and data == BMS_RESET_ACK_DATA:
            self._cdcm_reset_stage = "bms-reply"
            self.call_from_thread(self._on_cdcm_bms_ack)

    def _on_cdcm_reset_reply(self, ok: bool, data: bytes) -> None:
        """Step 2: the CDCM answered; on success send the BMS reset 0x61E."""
        rx = f"RX 0x{CDCM_DIAG_RESP_ID:03X} {data.hex(' ').upper()}"
        if not ok:
            self._on_cdcm_reset_failed(f"{rx} — the CDCM rejected the request.")
            return
        self._cdcm_reset_stage = "bms"
        self._set_cdcm_button("RESETTING BMS...", disabled=True)
        self._set_cdcm_status(
            f"{rx}  [green]CDCM latch cleared.[/]\n"
            f"TX 0x{BMS_RESET_ID:03X} {BMS_RESET_DATA.hex(' ').upper()}  "
            f"[dim]waiting for BMS ack on 0x{BMS_RESET_ACK_ID:03X}…[/]"
        )
        self._transmit_cdcm_frame(BMS_RESET_ID, BMS_RESET_DATA, BMS_RESET_ACK_ID)
        self._arm_cdcm_timeout(
            "bms",
            "The CDCM latch is cleared, but the BMS did not ack the reset on "
            f"0x{BMS_RESET_ACK_ID:03X}. Press again to retry.",
        )

    def _on_cdcm_bms_ack(self) -> None:
        """Step 3: BMS acked — clear the warning and hide the reset controls."""
        self._cdcm_reset_stage = "done"
        # Drop the pre-reset frames so only fresh ones can raise the warning again.
        with self._lock:
            for frame_id in (CDCM_ERROR_ID, CDCM_PTC_ID, EDL_DATA00_ID):
                self.latest_values.pop(frame_id, None)
        try:
            self.query_one("#cdcm-reset-banner", Static).remove_class("visible")
            reset_btn = self.query_one("#btn-cdcm-reset", Button)
            reset_btn.remove_class("visible")
            reset_btn.label = "RESET CDCM"
            reset_btn.disabled = False
        except Exception:
            pass
        self._set_cdcm_status(
            "[bold green]CDCM and BMS reset complete.[/] "
            f"RX 0x{BMS_RESET_ACK_ID:03X} {BMS_RESET_ACK_DATA.hex(' ').upper()}\n"
            "[dim]Put the car in Run and watch this view for ~10 s: if PTCHVMissing "
            "comes back, the heater still sees no HV.[/]"
        )

    def _on_cdcm_reset_failed(self, message: str) -> None:
        if self._cdcm_reset_stage in ("done", "failed"):
            return
        self._cdcm_reset_stage = "failed"
        self._set_cdcm_button("RESET FAILED — TRY AGAIN", disabled=False)
        self._set_cdcm_status(f"[bold red]{message}[/]")

    # ── lifecycle ─────────────────────────────────────────────────────────

    def action_quit(self) -> None:
        self._pause()
        self._stop_can()
        self._stop_recording()
        self._disconnect_bus()
        self.exit()


def run_tui(
    dbc_path: str | None = None,
    trc_path: str | None = None,
    tty_baudrate: int = 2_000_000,
    interface: str = "auto",
    port: str | None = None,
    elm_baudrate: int = ELM327_DEFAULT_BAUD,
    trace_dir: str | None = None,
) -> None:
    """Launch the Think-Diag TUI."""
    app = ThinkDiagApp(
        dbc_path=dbc_path,
        trc_path=trc_path,
        tty_baudrate=tty_baudrate,
        interface=interface,
        port=port,
        elm_baudrate=elm_baudrate,
        trace_dir=trace_dir,
    )
    app.run()
