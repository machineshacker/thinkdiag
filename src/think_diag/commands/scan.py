"""scan command."""

import typer
from rich.table import Table
from rich.text import Text

from think_diag.can import find_canable_devices
from think_diag.commands._common import app, console


@app.command()
def scan():
    """Scan for connected usb-can interfaces."""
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
