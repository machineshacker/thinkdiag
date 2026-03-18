"""list-messages command."""

from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from think_diag.can import load_dbc
from think_diag.commands._common import DbcOption, app, console


@app.command("list-messages")
def list_messages(
    dbc: DbcOption = None,
    hide_reserved: Annotated[
        bool, typer.Option("--hide-reserved", help="Hide messages with 'Reserved' in the name")
    ] = False,
):
    """List all messages in the THINKCAN database."""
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
