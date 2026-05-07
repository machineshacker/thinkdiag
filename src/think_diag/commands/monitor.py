"""monitor command."""

from pathlib import Path
from typing import Annotated, Optional

import typer

from think_diag.can import (
    TrcWriter,
    decode_message,
    find_canable_devices,
    load_dbc,
    open_bus,
    parse_filter_ids,
)
from think_diag.commands._common import (
    DbcOption,
    FilterNameOption,
    FilterOption,
    app,
    console,
    format_value,
)


@app.command()
def monitor(
    port: Annotated[
        Optional[str],
        typer.Option(help="Serial port (default: auto-detect)"),
    ] = None,
    dbc: DbcOption = None,
    filter: FilterOption = None,
    filter_name: FilterNameOption = None,
    raw: Annotated[bool, typer.Option("--raw", help="Show unknown/undecodable messages")] = False,
    trc: Annotated[
        Optional[Path],
        typer.Option("--trc", help="Save captured frames to a .trc trace file"),
    ] = None,
    baud: Annotated[
        int,
        typer.Option("--baud", help="Serial baud rate (default: 2000000 for binary protocol adapters)"),
    ] = 2_000_000,
    protocol: Annotated[
        str,
        typer.Option("--protocol", help="Frame protocol: auto, slcan, binary (default: auto)"),
    ] = "auto",
):
    """Monitor live car messages."""
    # Auto-detect port if not specified
    if port is None:
        devices = find_canable_devices()
        if not devices:
            console.print("[red]  No CANable devices found. Use --port to specify manually.[/]")
            raise typer.Exit(1)
        port = devices[0]["port"]
        console.print(f"[dim]  Auto-detected device on {port}[/]")

    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    filter_ids = parse_filter_ids(filter) if filter else None

    if protocol == "auto":
        from think_diag.can import detect_bus_protocol
        protocol = detect_bus_protocol(port, baud)
        console.print(f"[dim]  Detected protocol: {protocol}[/]")

    console.print(f"\n[bold green]  LIVE MONITOR[/] - {port} @ 500 kbit/s  [dim](serial {baud} baud, {protocol})[/]")
    console.print("  Press Ctrl+C to stop\n")

    bus = open_bus(port, tty_baudrate=baud, protocol=protocol)
    decoded_count = 0
    msg_num = 0

    trc_writer: TrcWriter | None = None
    if trc is not None:
        trc_writer = TrcWriter(trc)
        console.print(f"[dim]  Recording to {trc}[/]")

    console.print("[dim]  Waiting for CAN frames...[/]")
    try:
        while True:
            frame = bus.recv(timeout=2.0)
            if frame is None:
                console.print("[dim]  No frame in 2 s — bus open but no traffic?[/]")
                continue
            msg_num += 1

            # Write every frame to .trc (before filtering)
            if trc_writer is not None:
                trc_writer.write_frame(frame.arbitration_id, frame.data)

            if filter_ids and frame.arbitration_id not in filter_ids:
                continue
            if filter_name:
                try:
                    db_msg = db.get_message_by_frame_id(frame.arbitration_id)
                    if filter_name.lower() not in db_msg.name.lower():
                        continue
                except KeyError:
                    continue

            result = decode_message(db, frame.arbitration_id, frame.data)
            if result is None:
                if raw:
                    hex_data = " ".join(f"{b:02X}" for b in frame.data)
                    console.print(
                        f"[dim]{msg_num:>6}  "
                        f"0x{frame.arbitration_id:03X} ({frame.arbitration_id:>4})  "
                        f"[{hex_data}]  UNKNOWN[/]"
                    )
                continue

            name, decoded = result
            hex_data = " ".join(f"{b:02X}" for b in frame.data)
            console.print(
                f"[bold green]{msg_num:>6}[/]  "
                f"[bold yellow]{name}[/] "
                f"[dim](0x{frame.arbitration_id:03X})[/]  "
                f"[dim]\\[{hex_data}][/]"
            )
            for sig_name, sig_value in sorted(decoded.items()):
                sig_def = db.get_message_by_frame_id(frame.arbitration_id).get_signal_by_name(
                    sig_name
                )
                unit = sig_def.unit if sig_def else ""
                val_str = format_value(sig_value)
                unit_str = f" {unit}" if unit else ""
                console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

            decoded_count += 1
            console.print()

    except KeyboardInterrupt:
        pass
    finally:
        bus.shutdown()
        if trc_writer is not None:
            trc_writer.close()
            console.print(f"[bold]  Trace saved to {trc} ({msg_num} frames).[/]")
        console.print(
            f"\n[bold]  Stopped. {decoded_count} messages decoded "
            f"({msg_num} total frames).[/]"
        )
