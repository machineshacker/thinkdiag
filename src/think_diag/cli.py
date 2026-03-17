"""Main CLI entry point with subcommand groups."""

import typer
from rich.console import Console

app = typer.Typer(
    name="think-diag",
    help="Diagnostic tool for the Ford Think electric vehicle.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def status():
    """Show a summary of the vehicle's current status."""
    console.print("[bold green]think-diag[/] is installed and ready.")


@app.command()
def scan():
    """Scan for connected diagnostic interfaces."""
    console.print("[yellow]Scanning for interfaces...[/]")


if __name__ == "__main__":
    app()
