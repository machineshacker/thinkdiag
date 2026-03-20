"""CLI command modules — each file registers one command on the shared app."""

from think_diag.commands import (  # noqa: F401
    bms_status,
    decode,
    faults,
    list_messages,
    list_signals,
    monitor,
    probe,
    scan,
    status,
    summary,
    test,
    tui_cmd,
)
