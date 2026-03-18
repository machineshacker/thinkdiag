"""summary command."""

from pathlib import Path
from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from think_diag.can import decode_message, load_dbc, parse_trc_file
from think_diag.commands._common import DbcOption, app, console, format_value


@app.command()
def summary(
    trc_file: Annotated[Path, typer.Argument(help="Path to .trc trace file")],
    dbc: DbcOption = None,
):
    """Summarize .trc file."""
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
            val_str = format_value(sig_value)
            unit_str = f" {unit}" if unit else ""
            console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

    console.print()
