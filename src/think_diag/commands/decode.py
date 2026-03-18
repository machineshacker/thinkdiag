"""decode command."""

from pathlib import Path
from typing import Annotated, Optional

import typer

from think_diag.can import decode_message, load_dbc, parse_filter_ids, parse_trc_file
from think_diag.commands._common import (
    DbcOption,
    FilterNameOption,
    FilterOption,
    app,
    console,
    format_value,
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
    """Decode raw .trc file."""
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
            val_str = format_value(sig_value)
            unit_str = f" {unit}" if unit else ""
            console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

        decoded_count += 1
        console.print()

        if limit and decoded_count >= limit:
            break

    filter_note = f", {skipped_count} filtered out" if skipped_count else ""
    console.print(f"[dim]  --- {decoded_count} messages decoded{filter_note} ---[/]")
