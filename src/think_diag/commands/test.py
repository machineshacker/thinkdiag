"""test command."""

import time
from pathlib import Path
from typing import Annotated

import typer

from think_diag.can import decode_message, load_dbc, parse_filter_ids, parse_trc_line
from think_diag.commands._common import (
    DbcOption,
    FilterNameOption,
    FilterOption,
    app,
    console,
    format_value,
)


@app.command()
def test(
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
                    val_str = format_value(sig_value)
                    unit_str = f" {unit}" if unit else ""
                    console.print(f"  [cyan]{sig_name}[/]: [white]{val_str}{unit_str}[/]")

                decoded_count += 1
                console.print()

    except KeyboardInterrupt:
        console.print(f"\n[bold]  Stopped. {decoded_count} messages decoded.[/]")
