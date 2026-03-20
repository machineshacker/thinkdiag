"""Textual TUI for Think-Diag."""

from __future__ import annotations

import time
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
from think_diag.can import (
    BMS_RESET_ACK_DATA,
    BMS_RESET_ACK_ID,
    BMS_RESET_DATA,
    BMS_RESET_ID,
    TrcMessage,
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

PERFORMANCE_IDS: set[int] = {
    769,  # BMS_System_Data_0 (0x301) — current, voltage, mean temp
    770,  # BMS_System_Data_1 (0x302) — max discharge current
    611,  # PCU_Information_0 (0x263) — vehicle speed, SLI voltage, temps
}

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
            await self._show_table(
                "dashboard", "Charge / Discharge", CHARGE_DISCHARGE_IDS
            )
        elif btn == "btn-perf":
            await self._show_table("dashboard", "Performance", PERFORMANCE_IDS)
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
        await content.mount(RichLog(id="live-log", highlight=True, markup=True))
        self._read_can_live()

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
