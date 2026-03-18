"""faults command."""

from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.table import Table

from think_diag.can import (
    create_can_bus,
    decode_message,
    find_canable_devices,
    find_fault_signals,
    is_signal_faulted,
    load_dbc,
    parse_trc_file,
)
from think_diag.commands._common import DbcOption, app, console, format_value


@app.command()
def faults(
    trc_file: Annotated[
        Optional[Path],
        typer.Argument(help="Path to .trc trace file (omit for live monitoring)"),
    ] = None,
    port: Annotated[
        Optional[str],
        typer.Option(help="Serial port for live monitoring (default: auto-detect)"),
    ] = None,
    dbc: DbcOption = None,
    history: Annotated[
        bool, typer.Option("--history", help="Include latched and historic faults")
    ] = False,
):
    """Monitor car for hard faults and present active errors."""
    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    fault_map = find_fault_signals(db)
    if not history:
        # Filter out historic/latched fault signals, keep only active/present
        for fid in list(fault_map):
            try:
                msg_name = db.get_message_by_frame_id(fid).name
            except KeyError:
                continue
            if "Stored" in msg_name or "Faults_2" in msg_name or "Faults_3" in msg_name:
                del fault_map[fid]
                continue
            fault_map[fid] = [
                s for s in fault_map[fid]
                if not s.startswith(("History_Flt_", "Latched_Flt_", "VCUStored"))
            ]
            if not fault_map[fid]:
                del fault_map[fid]

    fault_ids = set(fault_map.keys())
    console.print(
        f"[dim]  Watching {sum(len(v) for v in fault_map.values())} "
        f"fault signals across {len(fault_map)} messages[/]"
    )

    # Track detected faults: (message_name, signal_name) -> value
    active_faults: dict[tuple[str, str], object] = {}

    def _process_frame(can_id: int, data: bytes) -> None:
        if can_id not in fault_ids:
            return
        result = decode_message(db, can_id, data)
        if result is None:
            return
        msg_name, decoded = result
        watch_signals = fault_map[can_id]
        for sig_name in watch_signals:
            if sig_name not in decoded:
                continue
            value = decoded[sig_name]
            key = (msg_name, sig_name)
            if is_signal_faulted(sig_name, value):
                if key not in active_faults:
                    val_str = format_value(value)
                    console.print(
                        f"  [bold red]FAULT[/]  "
                        f"[bold yellow]{msg_name}[/] [dim](0x{can_id:03X})[/]  "
                        f"[cyan]{sig_name}[/]: [red]{val_str}[/]"
                    )
                active_faults[key] = value
            else:
                if key in active_faults:
                    console.print(
                        f"  [green]CLEAR[/]  "
                        f"[bold yellow]{msg_name}[/] [dim](0x{can_id:03X})[/]  "
                        f"[cyan]{sig_name}[/]: [green]OK[/]"
                    )
                    del active_faults[key]

    def _print_summary() -> None:
        if not active_faults:
            console.print("\n[bold green]  No active faults detected.[/]")
            return

        console.print()
        table = Table(
            title="Active Faults",
            show_header=True,
            header_style="bold red",
            padding=(0, 1),
        )
        table.add_column("Source", style="yellow")
        table.add_column("Signal", style="cyan")
        table.add_column("Value", style="red")

        for (msg_name, sig_name), value in sorted(active_faults.items()):
            table.add_row(msg_name, sig_name, format_value(value))

        console.print(table)
        console.print(
            f"\n[bold red]  {len(active_faults)} active fault(s) detected.[/]"
        )

    if trc_file is not None:
        # Trace file mode
        console.rule(f"[bold cyan]Fault Scan: {trc_file.name}[/]")
        messages = parse_trc_file(trc_file)

        for msg in messages:
            _process_frame(msg.can_id, msg.data)

        _print_summary()
    else:
        # Live monitoring mode
        if port is None:
            devices = find_canable_devices()
            if not devices:
                console.print(
                    "[red]  No CANable devices found. Use --port to specify manually.[/]"
                )
                raise typer.Exit(1)
            port = devices[0]["port"]
            console.print(f"[dim]  Auto-detected device on {port}[/]")

        console.print(f"\n[bold red]  FAULT MONITOR[/] - {port} @ 500 kbit/s")
        console.print("  Press Ctrl+C to stop\n")

        bus = create_can_bus(port)
        try:
            for frame in bus:
                _process_frame(frame.arbitration_id, frame.data)
        except KeyboardInterrupt:
            pass
        finally:
            bus.shutdown()
            _print_summary()
