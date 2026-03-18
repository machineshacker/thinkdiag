"""scan command."""

from typing import Annotated

import typer
from rich.table import Table
from rich.text import Text

from think_diag.can import find_canable_devices, list_serial_devices
from think_diag.commands._common import app, console


def _print_device_table(devices: list[dict[str, str]], numbered: bool = False) -> None:
    table = Table(show_header=True, header_style="bold")
    if numbered:
        table.add_column("#", style="dim", justify="right")
    table.add_column("Port")
    table.add_column("VID:PID")
    table.add_column("Manufacturer")
    table.add_column("Product")

    for i, dev in enumerate(devices, 1):
        row = [
            Text(dev["port"], style="bold green"),
            f"{dev['vid']}:{dev['pid']}",
            dev["manufacturer"],
            dev["product"],
        ]
        if numbered:
            table.add_row(str(i), *row)
        else:
            table.add_row(*row)

    console.print(table)


def prompt_device_selection(devices: list[dict[str, str]]) -> dict[str, str]:
    """Prompt the user to select a device from a numbered list. Returns the chosen device."""
    _print_device_table(devices, numbered=True)
    console.print()
    choice = typer.prompt(
        f"Select device [1-{len(devices)}]",
        default="1",
    )
    try:
        index = int(choice) - 1
        if not (0 <= index < len(devices)):
            raise ValueError
    except ValueError:
        console.print(f"[red]  Invalid selection: {choice!r}[/]")
        raise typer.Exit(1)
    selected = devices[index]
    console.print(f"\n[green]  Selected:[/] {selected['port']} — {selected['product']}")
    return selected


@app.command()
def scan(
    all_devices: Annotated[
        bool,
        typer.Option("--all", help="List all USB serial devices, not just CANable"),
    ] = False,
):
    """Scan for connected usb-can interfaces."""
    if all_devices:
        console.print("[yellow]Scanning for all USB serial devices...[/]\n")
        devices = list_serial_devices()
        if not devices:
            console.print("[red]  No USB serial devices found.[/]")
            raise typer.Exit(1)
        console.print(f"[green]  Found {len(devices)} device(s)[/]\n")
        selected = prompt_device_selection(devices)
        console.print(f"\n[dim]  Port: {selected['port']}[/]")
    else:
        console.print("[yellow]Scanning for CANable devices...[/]\n")
        devices = find_canable_devices()
        if not devices:
            console.print("[red]  No CANable devices found.[/]")
            console.print("[dim]  Use --all to list all USB serial devices.[/]")
            raise typer.Exit(1)
        _print_device_table(devices)
        console.print(f"\n[green]  Found {len(devices)} device(s)[/]")
