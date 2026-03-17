"""Main CLI entry point with subcommand groups."""

import time
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from think_diag.can import (
    create_can_bus,
    decode_message,
    find_canable_devices,
    find_fault_signals,
    is_signal_faulted,
    load_dbc,
    parse_filter_ids,
    parse_trc_file,
    parse_trc_line,
)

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

THINK_CAR = r"""
                                      .:x&&&$$$XXx++;: .:;:::;;;;;+++;;+x$$$&&&&&&&&&&&$X;.
                                   .;x$&&$;:;;::: .:;+:.:;++x++xxx;:;+++++::;+++;::+xXX$&&X+:
                                 :++$&&X:;+::..:.::;+x:+xx+;:...::.:. ..:::..:: :::;;.::+&$Xx;.
                              :;+$XXX:..: ::::.:::.;+.xx.:.. :::. .::::::.::..::.;:..:::;+X;+X+:
                            :+$&&X;;;.:.:....:.;;;+;+Xx::;::.::: ...... ..::..::.:::...:::X+:;x+:
                         .:+X$X+;:;::::.::: . .++;:XX;:;:+:..:..  ....:....::.::..::;;;:..+X; ;x+.
                       .;Xx+X+..:.:.::;;:::.::+;:XX+;:::;;..  .. ..  ... .....::....:..;;;:X; .;x;
                  .:+XX+++;;;::.:.. .::::::;x+:;XX;:: :.:. .  .... ..  ....:;::: ... .:;:;:x;. .+x;
             .;+;:x&&x++x::;:. ..:.: ..:.:++.;X+;: :;xX$$$Xx:...  .:.......:.:::+xxXXX+;:+++;   :+x
          .:;+X+++$&X++:;;;;;;;::;+;+;::xX+;x+;..:.X&$$$$&$&X:::;;:;+xxxxxx+;+xXXXXXXXXXxxx+:.....;
        .;+xXX;::;+$x;;.;;+;;;;+;:::;:;X;;XX;...::;Xx;:;;+X++XXXXXxXXxxxxxx++xx+;:.     ..       .
      .:;++xx+:++::x$$X;;;++XXXX:xx+;;;;$&X::::;++;;X$X+;++;:+++++++:...    ..:::...   .....      .
     .:;;::++: :;; .::::+x+;+X$X;X+++;:+;;++++;++;:.;;;::;xx;..     ...  ..:::.....     .         :
    .;;:...;+;;+;;.:::::;;;::;;;;;+;:::;+++;;:::;;:;+xx;..         .....  .: .....  ...  ......  .+
   :;;:.. .::;;:.:::..  ....:::::::...:.:.   . ::;++x+:  ....       ...    .:.     ...::..  ;;;  :+
 .:;;:.. .::::::::::         ...... :... .. .. ....:                            ... .:::.:+xX+Xx+;+
 ;;;:.. .::::.  ::::      .     .. .....:..  . . ...                           .:. :::.+xXXx+;+xXX+
 ;;:..... .. ...:::       .:.   ... ..  . .. . ... .                           ...::.;X$x;: .   ;$$
 ;;.:.:......::::.        . :::.::..... ....   . . .                           ..:..;$x:::;;++: +&$
 :::.::...:;;;;:.  ..   ...:::.:;;:. ..  ..    .  .                            . . ;Xx:;+;;+XXx;&&;
 ..:.:::::::::.     .....    :;;XX$XXXx;..   .                         ..  .     .:xX.;+;;;:::Xx&+
 ..::.::::..  .   ...    :+XXXXx;;+XXXXXXX+: ...                .... .......  ..  ;X:::+:::.:.+X&.
 : .::::::...:;:...   ;+XXXXx+::;;+;;:.;xXXx: . .          ... ... .......::;+xx;;X+. :x;:..:::&+
 ::..::;:::::;:;.  .:+XXx;:::;:::::::::::.;xx:. .    ....  . .     :.;+xxxxXXxxxX$+:. :+;:.;;;$x.
 :;:::.::;;;:;+;:.;+XX+.:::::;;;:;.:+x;:::.:x+.:::.  ..... . :;+xxxxXXxXXXXX;.  ;&&&x::+X+:+$&+.
 + :::::.......:.:XX+:++;.;xX$xX;;x;:;;;:.: +x.:::.. ..:;+xxxxXxxxxXx;.          ;X&&&&&$X$&$;
 x:. ........::..+X:.;+:;+:;:x;$xX++x;++;.:.xx .:+++xxxXxxxxXx;:                   :X&&&&&X:
 ++:  . .. ......x$.:;::xXx:;;;;X+:x+$;$+.:X&$xxXXxxxxx+:
 :x+:.... ...  .;+&;:;.+X+X$X;::;::;;+.$x.X&&$XXx;
  :+++:.:::.. ..+;&x.:;XX+X+.+:::;:::++xx;&&:
   :++X++;+;.::.x+&&:..XX+:+;&X;.:::;.+x:&&;
     .;+XxxXx++xX:x&x  XX:x;xX;x;;:;;x;+&&+
           ;+xX+: :&&$;;XXX$$:;;.:;X+:$&$;
                   ;$&&$:+XX;;;+++x$&&&x:
"""

_HELP_TEXT = (
    "Diagnostic tool for the Ford Think electric vehicle.\n\n"
    "\b\n" + THINK_LOGO + "\n"
    #"\b\n" + THINK_CAR
)

app = typer.Typer(
    name="think-diag",
    help=_HELP_TEXT,
    no_args_is_help=True,
)
console = Console()

# Common options
DbcOption = Annotated[
    Optional[str], typer.Option("--dbc", help="Path to DBC file (default: auto-detect ThinkCAN.dbc)")
]
FilterOption = Annotated[
    Optional[str],
    typer.Option("--filter", help="Comma-separated CAN IDs to show (decimal or 0x hex)"),
]
FilterNameOption = Annotated[
    Optional[str],
    typer.Option("--filter-name", help="Filter messages by name (substring match)"),
]


@app.command()
def status():
    """Show a summary of the vehicle's current status."""
    console.print("[bold green]think-diag[/] is installed and ready.")


@app.command()
def scan():
    """Scan for connected CANable diagnostic interfaces."""
    console.print("[yellow]Scanning for CANable devices...[/]\n")
    devices = find_canable_devices()

    if not devices:
        console.print("[red]  No CANable devices found.[/]")
        console.print("[dim]  Check that the device is plugged in and /dev/ttyUSB* is accessible.[/]")
        raise typer.Exit(1)

    table = Table(show_header=True, header_style="bold")
    table.add_column("Port")
    table.add_column("VID:PID")
    table.add_column("Manufacturer")
    table.add_column("Product")

    for dev in devices:
        table.add_row(
            Text(dev["port"], style="bold green"),
            f"{dev['vid']}:{dev['pid']}",
            dev["manufacturer"],
            dev["product"],
        )

    console.print(table)
    console.print(f"\n[green]  Found {len(devices)} device(s)[/]")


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
):
    """Monitor live CAN bus traffic from a CANable device."""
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

    console.print(f"\n[bold green]  LIVE MONITOR[/] - {port} @ 500 kbit/s")
    console.print("  Press Ctrl+C to stop\n")

    bus = create_can_bus(port)
    decoded_count = 0
    msg_num = 0

    try:
        for frame in bus:
            msg_num += 1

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
                val_str = _format_value(sig_value)
                unit_str = f" {unit}" if unit else ""
                console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

            decoded_count += 1
            console.print()

    except KeyboardInterrupt:
        pass
    finally:
        bus.shutdown()
        console.print(
            f"\n[bold]  Stopped. {decoded_count} messages decoded "
            f"({msg_num} total frames).[/]"
        )


@app.command()
def decode(
    trc_file: Annotated[Path, typer.Argument(help="Path to .trc trace file")],
    dbc: DbcOption = None,
    filter: FilterOption = None,
    filter_name: FilterNameOption = None,
    raw: Annotated[bool, typer.Option("--raw", help="Show unknown/undecodable messages")] = False,
    limit: Annotated[Optional[int], typer.Option(help="Max decoded messages to show")] = None,
):
    """Decode CAN messages from a .trc trace file."""
    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    filter_ids = parse_filter_ids(filter) if filter else None
    messages = parse_trc_file(trc_file)

    console.rule(f"[bold cyan]{trc_file.name}[/]")

    decoded_count = 0
    skipped_count = 0

    for msg in messages:
        if filter_ids and msg.can_id not in filter_ids:
            skipped_count += 1
            continue
        if filter_name:
            try:
                db_msg = db.get_message_by_frame_id(msg.can_id)
                if filter_name.lower() not in db_msg.name.lower():
                    skipped_count += 1
                    continue
            except KeyError:
                skipped_count += 1
                continue

        result = decode_message(db, msg.can_id, msg.data)
        if result is None:
            if raw:
                hex_data = " ".join(f"{b:02X}" for b in msg.data)
                console.print(
                    f"[dim]{msg.msg_num:>6}  {msg.time_ms:>10.1f}ms  "
                    f"0x{msg.can_id:03X} ({msg.can_id:>4})  [{hex_data}]  UNKNOWN[/]"
                )
            continue

        name, decoded = result
        hex_data = " ".join(f"{b:02X}" for b in msg.data)
        console.print(
            f"[bold green]{msg.msg_num:>6}[/]  "
            f"[dim]{msg.time_ms:>10.1f}ms[/]  "
            f"[bold yellow]{name}[/] "
            f"[dim](0x{msg.can_id:03X})[/]  "
            f"[dim]\\[{hex_data}][/]"
        )

        for sig_name, sig_value in sorted(decoded.items()):
            sig_def = db.get_message_by_frame_id(msg.can_id).get_signal_by_name(sig_name)
            unit = sig_def.unit if sig_def else ""
            val_str = _format_value(sig_value)
            unit_str = f" {unit}" if unit else ""
            console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

        decoded_count += 1
        console.print()

        if limit and decoded_count >= limit:
            break

    filter_note = f", {skipped_count} filtered out" if skipped_count else ""
    console.print(f"[dim]  --- {decoded_count} messages decoded{filter_note} ---[/]")


@app.command()
def summary(
    trc_file: Annotated[Path, typer.Argument(help="Path to .trc trace file")],
    dbc: DbcOption = None,
):
    """Print a summary of all messages found in a trace file."""
    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    messages = parse_trc_file(trc_file)

    # Collect stats
    msg_counts: dict[int, int] = {}
    msg_first_data: dict[int, tuple[bytes, float]] = {}
    for msg in messages:
        if msg.can_id not in msg_counts:
            msg_counts[msg.can_id] = 0
            msg_first_data[msg.can_id] = (msg.data, msg.time_ms)
        msg_counts[msg.can_id] += 1

    console.rule(f"[bold cyan]Trace Summary: {trc_file.name}[/]")
    console.print(f"  Total messages: {len(messages)}")
    console.print(f"  Unique CAN IDs: {len(msg_counts)}")
    console.print()

    # Message table
    table = Table(show_header=True, header_style="bold", padding=(0, 1))
    table.add_column("ID (hex)", justify="right")
    table.add_column("ID (dec)", justify="right")
    table.add_column("Count", justify="right")
    table.add_column("Message Name", min_width=30)
    table.add_column("Sender")

    for can_id in sorted(msg_counts.keys()):
        count = msg_counts[can_id]
        try:
            db_msg = db.get_message_by_frame_id(can_id)
            name = db_msg.name
            sender = db_msg.senders[0] if db_msg.senders else "?"
            style = "green"
        except KeyError:
            name = "-- unknown --"
            sender = "?"
            style = "dim"

        table.add_row(
            f"0x{can_id:03X}",
            str(can_id),
            f"{count}x",
            Text(name, style=style),
            Text(sender, style="dim"),
        )

    console.print(table)
    console.print()

    # First decoded values
    console.print("[bold]  First decoded values per message:[/]")
    console.print(f"  {'─' * 70}")

    for can_id in sorted(msg_counts.keys()):
        result = decode_message(db, can_id, msg_first_data[can_id][0])
        if result is None:
            continue

        name, decoded = result
        if not decoded:
            continue
        if all(v == 0 for v in decoded.values() if isinstance(v, (int, float))):
            continue

        time_ms = msg_first_data[can_id][1]
        console.print(
            f"\n  [bold yellow]{name}[/] [dim](0x{can_id:03X}) @ {time_ms:.1f}ms[/]"
        )
        for sig_name, sig_value in sorted(decoded.items()):
            if isinstance(sig_value, (int, float)) and sig_value == 0:
                continue
            sig_def = db.get_message_by_frame_id(can_id).get_signal_by_name(sig_name)
            unit = sig_def.unit if sig_def else ""
            val_str = _format_value(sig_value)
            unit_str = f" {unit}" if unit else ""
            console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

    console.print()


@app.command()
def live(
    trc_file: Annotated[Path, typer.Argument(help="Path to .trc trace file")],
    dbc: DbcOption = None,
    filter: FilterOption = None,
    filter_name: FilterNameOption = None,
    speed: Annotated[float, typer.Option(help="Replay speed multiplier")] = 1.0,
):
    """Replay a trace file with timing, simulating live data."""
    db = load_dbc(dbc)
    console.print(f"[dim]  Loaded {len(db.messages)} messages from DBC[/]")

    filter_ids = parse_filter_ids(filter) if filter else None

    console.print(f"\n[bold green]  LIVE REPLAY[/] - {trc_file.name}")
    console.print(f"  Speed: {speed}x  |  Press Ctrl+C to stop\n")

    last_time = 0.0
    decoded_count = 0

    try:
        with open(trc_file) as f:
            for line in f:
                msg = parse_trc_line(line)
                if msg is None:
                    continue

                if filter_ids and msg.can_id not in filter_ids:
                    continue
                if filter_name:
                    try:
                        db_msg = db.get_message_by_frame_id(msg.can_id)
                        if filter_name.lower() not in db_msg.name.lower():
                            continue
                    except KeyError:
                        continue

                # Simulate timing
                if last_time > 0:
                    delay = (msg.time_ms - last_time) / 1000.0 / speed
                    if delay > 0:
                        time.sleep(min(delay, 2.0))
                last_time = msg.time_ms

                result = decode_message(db, msg.can_id, msg.data)
                if result is None:
                    continue

                name, decoded = result
                hex_data = " ".join(f"{b:02X}" for b in msg.data)
                console.print(
                    f"[bold green]{msg.msg_num:>6}[/]  "
                    f"[dim]{msg.time_ms:>10.1f}ms[/]  "
                    f"[bold yellow]{name}[/] "
                    f"[dim](0x{msg.can_id:03X})[/]  "
                    f"[dim]\\[{hex_data}][/]"
                )
                for sig_name, sig_value in sorted(decoded.items()):
                    sig_def = db.get_message_by_frame_id(msg.can_id).get_signal_by_name(sig_name)
                    unit = sig_def.unit if sig_def else ""
                    val_str = _format_value(sig_value)
                    unit_str = f" {unit}" if unit else ""
                    console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

                decoded_count += 1
                console.print()

    except KeyboardInterrupt:
        console.print(f"\n[bold]  Stopped. {decoded_count} messages decoded.[/]")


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
    """Monitor CAN bus for hard faults and present active errors."""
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
                    val_str = _format_value(value)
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
            table.add_row(msg_name, sig_name, _format_value(value))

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


@app.command("list-messages")
def list_messages(
    dbc: DbcOption = None,
    hide_reserved: Annotated[
        bool, typer.Option("--hide-reserved", help="Hide messages with 'Reserved' in the name")
    ] = False,
):
    """List all messages defined in the DBC database."""
    db = load_dbc(dbc)

    table = Table(title="ThinkCAN.dbc Message Database", show_header=True, header_style="bold")
    table.add_column("ID (hex)", justify="right")
    table.add_column("ID (dec)", justify="right")
    table.add_column("Message Name", min_width=30)
    table.add_column("DLC", justify="right")
    table.add_column("Signals", justify="right")

    shown = 0
    for msg in sorted(db.messages, key=lambda m: m.frame_id):
        if hide_reserved and "reserved" in msg.name.lower():
            continue
        sig_count = len(msg.signals)
        style = "green" if sig_count > 0 else "dim"
        table.add_row(
            f"0x{msg.frame_id:03X}",
            str(msg.frame_id),
            Text(msg.name, style=style),
            str(msg.length),
            str(sig_count),
        )
        shown += 1

    console.print(table)
    hidden = len(db.messages) - shown
    hidden_note = f" ({hidden} reserved hidden)" if hidden else ""
    console.print(f"\n  {shown} messages shown{hidden_note}")


@app.command("list-signals")
def list_signals(
    message: Annotated[str, typer.Argument(help="Message name or ID (decimal or 0x hex)")],
    dbc: DbcOption = None,
):
    """List all signals for a specific message."""
    db = load_dbc(dbc)

    # Try by ID first, then by name substring
    msg = None
    try:
        msg_id = int(message, 0)
        msg = db.get_message_by_frame_id(msg_id)
    except (ValueError, KeyError):
        pass

    if msg is None:
        for m in db.messages:
            if message.lower() in m.name.lower():
                msg = m
                break

    if msg is None:
        console.print(f"[red]  Message '{message}' not found.[/]")
        raise typer.Exit(1)

    console.print(
        f"\n[bold]  {msg.name}[/] "
        f"[dim](0x{msg.frame_id:03X} / {msg.frame_id}) DLC={msg.length}[/]\n"
    )

    table = Table(show_header=True, header_style="bold", padding=(0, 1))
    table.add_column("Signal", min_width=30)
    table.add_column("Start", justify="right")
    table.add_column("Len", justify="right")
    table.add_column("Factor", justify="right")
    table.add_column("Offset", justify="right")
    table.add_column("Unit")
    table.add_column("Range")

    for sig in sorted(msg.signals, key=lambda s: s.start):
        factor = str(sig.scale) if sig.scale != 1 else "-"
        offset = str(sig.offset) if sig.offset != 0 else "-"
        unit = sig.unit or "-"
        rng = f"[{sig.minimum}|{sig.maximum}]" if sig.minimum != sig.maximum else "-"

        table.add_row(
            Text(sig.name, style="cyan"),
            str(sig.start),
            str(sig.length),
            factor,
            offset,
            unit,
            rng,
        )

    console.print(table)


def _format_value(value: object) -> str:
    """Format a signal value for display."""
    if isinstance(value, float):
        if value == int(value):
            return str(int(value))
        return f"{value:.4g}"
    return str(value)


if __name__ == "__main__":
    app()
