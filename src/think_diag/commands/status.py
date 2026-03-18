"""status command."""

from think_diag.commands._common import app, console


@app.command()
def status():
    """Show a summary of the tool's status."""
    console.print("[bold green]think-diag[/] is installed and ready.")
