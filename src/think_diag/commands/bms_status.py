"""bms-status command — decode BMS fault codes from EDL_Data00 (0x610)."""

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from rich.panel import Panel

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
    decode_message,
    find_canable_devices,
    load_dbc,
    open_bus,
    parse_trc_file,
    send_can_frame,
)
from think_diag.commands._common import DbcOption, app, console, format_value


@app.command("bms-status")
def bms_status(
    trc_file: Annotated[
        Optional[Path],
        typer.Argument(help="Path to .trc trace file (omit for live monitoring)"),
    ] = None,
    port: Annotated[
        Optional[str],
        typer.Option(help="Serial port for live monitoring (default: auto-detect)"),
    ] = None,
    dbc: DbcOption = None,
    reset: Annotated[
        bool,
        typer.Option("--reset", help="Send BMS reset command (0x61E) to clear service faults"),
    ] = False,
):
    """Check BMS status: contactor conditions and highest error reason from EDL_Data00."""
    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    last_contactor: int | None = None
    last_err: int | None = None
    extra_signals: dict[str, object] = {}

    def _process_frame(can_id: int, data: bytes) -> None:
        nonlocal last_contactor, last_err, extra_signals
        if can_id != EDL_DATA00_ID:
            return
        result = decode_message(db, can_id, data)
        if result is None:
            return
        _name, decoded = result

        contactor = decoded.get("BMS_Contactor_Conditions_Code")
        err = decoded.get("BMS_Highest_Err_Reason")

        changed = False
        if contactor is not None:
            code = int(contactor) if isinstance(contactor, (int, float)) else None
            if code is not None and code != last_contactor:
                last_contactor = code
                changed = True

        if err is not None:
            code = int(err) if isinstance(err, (int, float)) else None
            if code is not None and code != last_err:
                last_err = code
                changed = True

        # Capture remaining signals for the summary table.
        for sig, val in decoded.items():
            if sig not in ("BMS_Contactor_Conditions_Code", "BMS_Highest_Err_Reason"):
                extra_signals[sig] = val

        if changed:
            _print_status()

    def _print_status() -> None:
        contactor_desc = decode_contactor_code(last_contactor) if last_contactor is not None else "N/A"
        err_desc = decode_err_reason(last_err) if last_err is not None else "N/A"

        if last_contactor is not None and last_contactor == 0:
            contactor_style = "bold green"
        else:
            contactor_style = "bold red"

        if last_err is not None and last_err == 0:
            err_style = "bold green"
        else:
            err_style = "bold red"

        if needs_bms_reset(last_contactor, last_err):
            console.print(
                "  [bold red on white] BMS Reset Required [/]  "
                "[dim]Service Category Fault[/]"
            )
        console.print(
            f"  [{contactor_style}]Contactor[/]  "
            f"[dim]({last_contactor})[/]  {contactor_desc}"
        )
        console.print(
            f"  [{err_style}]Error[/]      "
            f"[dim]({last_err})[/]  {err_desc}"
        )

    def _print_summary() -> None:
        console.print()
        if needs_bms_reset(last_contactor, last_err):
            console.print(
                Panel(
                    "[bold red]BMS Reset Required[/]\n"
                    "[dim]Service Category Fault detected — fault codes must be cleared via 0x61E command.[/]",
                    border_style="red",
                    padding=(0, 2),
                )
            )
        table = Table(
            title="BMS Status (EDL_Data00 — 0x610)",
            show_header=True,
            header_style="bold cyan",
            padding=(0, 1),
        )
        table.add_column("Field", style="cyan")
        table.add_column("Code", style="yellow", justify="right")
        table.add_column("Description")

        contactor_desc = decode_contactor_code(last_contactor) if last_contactor is not None else "No data"
        err_desc = decode_err_reason(last_err) if last_err is not None else "No data"

        ok_contactor = last_contactor is not None and last_contactor == 0
        ok_err = last_err is not None and last_err == 0

        table.add_row(
            "Contactor Conditions",
            str(last_contactor) if last_contactor is not None else "--",
            f"[green]{contactor_desc}[/]" if ok_contactor else f"[red]{contactor_desc}[/]",
        )
        table.add_row(
            "Highest Error Reason",
            str(last_err) if last_err is not None else "--",
            f"[green]{err_desc}[/]" if ok_err else f"[red]{err_desc}[/]",
        )

        console.print(table)

        if extra_signals:
            sig_table = Table(
                title="Additional EDL_Data00 Signals",
                show_header=True,
                header_style="bold dim",
                padding=(0, 1),
            )
            sig_table.add_column("Signal", style="cyan")
            sig_table.add_column("Value", style="yellow")
            for sig, val in sorted(extra_signals.items()):
                sig_table.add_row(sig, format_value(val))
            console.print(sig_table)

        if last_contactor is None and last_err is None:
            console.print(
                "\n[bold yellow]  No EDL_Data00 (0x610) frames found.[/]"
                "\n[dim]  Is the BMS powered on?[/]"
            )

    if trc_file is not None:
        if reset:
            console.print("[red]  --reset is not available in trace file mode.[/]")
            raise typer.Exit(1)
        console.rule(f"[bold cyan]BMS Status: {trc_file.name}[/]")
        messages = parse_trc_file(trc_file)
        for msg in messages:
            _process_frame(msg.can_id, msg.data)
        _print_summary()
    else:
        if port is None:
            devices = find_canable_devices()
            if not devices:
                console.print(
                    "[red]  No CANable devices found. Use --port to specify manually.[/]"
                )
                raise typer.Exit(1)
            port = devices[0]["port"]
            console.print(f"[dim]  Auto-detected device on {port}[/]")

        bus = open_bus(port)

        if reset:
            import time

            console.print(f"\n[bold cyan]  BMS RESET[/] — {port} @ 500 kbit/s")

            # First read current status to confirm there's a service fault.
            console.print("  Reading current BMS status…")
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                try:
                    frame = bus.recv(timeout=0.5)
                except Exception:
                    break
                if frame is None:
                    continue
                _process_frame(frame.arbitration_id, frame.data)
                if last_contactor is not None:
                    break

            if not needs_bms_reset(last_contactor, last_err):
                console.print("[yellow]  No Service Category Fault detected — reset not needed.[/]")
                _print_summary()
                bus.shutdown()
                return

            _print_summary()
            console.print("\n  [bold]Sending reset command (0x61E)…[/]")
            send_can_frame(bus, BMS_RESET_ID, BMS_RESET_DATA)

            # Wait for acknowledgement (0x61F).
            console.print("  Waiting for BMS acknowledgement (0x61F)…")
            ack_received = False
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                try:
                    frame = bus.recv(timeout=0.5)
                except Exception:
                    break
                if frame is None:
                    continue
                if (
                    frame.arbitration_id == BMS_RESET_ACK_ID
                    and bytes(frame.data) == BMS_RESET_ACK_DATA
                ):
                    ack_received = True
                    break
                # Keep updating status while waiting.
                _process_frame(frame.arbitration_id, frame.data)

            if ack_received:
                console.print("\n  [bold green]RESET SUCCESSFUL[/]")
                console.print("  [dim]BMS acknowledged fault clear (0x61F: 04 11 AA …)[/]")

                # Read updated status for a few seconds.
                console.print("  Reading updated status…\n")
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    try:
                        frame = bus.recv(timeout=0.5)
                    except Exception:
                        break
                    if frame is None:
                        continue
                    _process_frame(frame.arbitration_id, frame.data)
                _print_summary()
            else:
                console.print("\n  [bold red]RESET FAILED[/]")
                console.print("  [dim]No acknowledgement received from BMS within 10 seconds.[/]")

            bus.shutdown()
        else:
            console.print(f"\n[bold cyan]  BMS STATUS MONITOR[/] — {port} @ 500 kbit/s")
            console.print("  Waiting for EDL_Data00 (0x610)… Press Ctrl+C to stop\n")

            try:
                for frame in bus:
                    _process_frame(frame.arbitration_id, frame.data)
            except KeyboardInterrupt:
                pass
            finally:
                bus.shutdown()
                _print_summary()
