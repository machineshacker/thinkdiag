"""list-signals command."""

from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from think_diag.can import load_dbc
from think_diag.commands._common import DbcOption, app, console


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
