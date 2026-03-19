"""tui command — launch the interactive terminal user interface."""

from pathlib import Path
from typing import Annotated, Optional

import typer

from think_diag.commands._common import DbcOption, app


@app.command()
def tui(
    trc_file: Annotated[
        Optional[Path],
        typer.Argument(help="Path to .trc trace file (omit for live CAN mode)"),
    ] = None,
    dbc: DbcOption = None,
    baud: Annotated[
        int,
        typer.Option("--baud", help="Serial baud rate for SLCAN adapter (default: 2000000)"),
    ] = 2_000_000,
):
    """Launch the interactive terminal user interface.

    Without a trace file, connects to a live CANable device.
    With a trace file, loads the data for offline analysis and replay.
    """
    from think_diag.tui import run_tui

    if trc_file is not None and not trc_file.exists():
        raise typer.BadParameter(f"Trace file not found: {trc_file}")

    run_tui(dbc_path=dbc, trc_path=str(trc_file) if trc_file else None, tty_baudrate=baud)
