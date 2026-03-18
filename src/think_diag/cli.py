"""Main CLI entry point — commands are registered via think_diag.commands."""

import think_diag.commands  # noqa: F401  — registers all commands on app
from think_diag.commands._common import app

if __name__ == "__main__":
    app()
