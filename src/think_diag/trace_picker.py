"""Modal screen for choosing a .trc file (or switching back to live CAN)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Static

from think_diag.trace import (
    TraceSummary,
    clean_path_input,
    find_trace_files,
    format_trace_time,
    summarize_trace,
)

# Returned by the picker when the user chooses live CAN instead of a trace.
LIVE_CAN = "live"


def _short_dir(path: Path) -> str:
    """Folder shown relative to cwd or home when that's shorter."""
    for base, prefix in ((Path.cwd(), "."), (Path.home(), "~")):
        try:
            rel = path.relative_to(base)
        except ValueError:
            continue
        return prefix if str(rel) == "." else f"{prefix}/{rel}"
    return str(path)


class TracePickerScreen(ModalScreen[Path | str | None]):
    """List traces from the search folders; filter, paste a path or pick one.

    Dismisses with the chosen Path, LIVE_CAN, or None on cancel.
    """

    DEFAULT_CSS = """
    TracePickerScreen {
        align: center middle;
        background: #0a0a14 70%;
    }
    #tp-dialog {
        width: 110;
        max-width: 100%;
        height: 80%;
        background: #12141c;
        border: tall #cc8855;
        padding: 1 2;
    }
    #tp-title {
        color: #cc8855;
        text-style: bold;
        margin-bottom: 1;
    }
    #tp-input {
        margin-bottom: 1;
    }
    #tp-table {
        height: 1fr;
    }
    #tp-hint {
        color: #8899aa;
        height: auto;
        margin: 1 0;
    }
    #tp-buttons {
        height: 1;
    }
    #tp-buttons Button {
        width: auto;
        min-width: 12;
        height: 1;
        margin: 0 2 0 0;
        padding: 0 2;
        border: none;
        background: #475466;
        color: #ccddef;
        text-style: bold;
    }
    #tp-buttons Button:focus {
        text-style: bold underline;
    }
    #tp-load {
        background: #cc8855;
        color: #1a1c24;
    }
    """

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("down", "focus_table", show=False),
    ]

    def __init__(
        self,
        search_dirs: list[Path],
        current: Path | None = None,
        recent: list[Path] | None = None,
    ):
        super().__init__()
        self.search_dirs = search_dirs
        self.current = current.resolve() if current else None
        self.recent = [p.resolve() for p in recent or []]
        self._summaries: list[TraceSummary] = []
        # Rows that hold no CAN frames (empty or aborted recordings).
        self._empty: set[str] = set()

    def compose(self) -> ComposeResult:
        with Vertical(id="tp-dialog"):
            yield Static("LOAD TRACE FILE", id="tp-title")
            yield Input(
                placeholder="Type to filter, or paste / drop a .trc path or folder and press Enter",
                id="tp-input",
            )
            yield DataTable(id="tp-table", cursor_type="row", zebra_stripes=True)
            yield Static("", id="tp-hint")
            with Horizontal(id="tp-buttons"):
                yield Button("LOAD", id="tp-load")
                yield Button("LIVE CAN", id="tp-live")
                yield Button("CANCEL", id="tp-cancel")

    def on_mount(self) -> None:
        table = self.query_one("#tp-table", DataTable)
        table.add_columns("File", "Folder", "Recorded", "Length", "Frames", "Size")
        self._scan()
        self.query_one("#tp-input", Input).focus()

    # ── data ──────────────────────────────────────────────────────────────

    def _scan(self) -> None:
        """Summarise every candidate: recent first, then newest first,
        with traces that hold no frames pushed to the bottom."""
        found = find_trace_files(self.search_dirs)
        ordered = [p for p in self.recent if p in found or p.is_file()]
        ordered += [p for p in found if p not in ordered]
        summaries = []
        for p in ordered:
            try:
                summaries.append(summarize_trace(p))
            except OSError:
                continue
        self._summaries = [s for s in summaries if s.frames] + [
            s for s in summaries if not s.frames
        ]
        self._empty = {str(s.path) for s in summaries if not s.frames}
        self._fill(self.query_one("#tp-input", Input).value)

    def _fill(self, filter_text: str = "") -> None:
        table = self.query_one("#tp-table", DataTable)
        table.clear()
        needle = filter_text.strip().lower()
        cursor_row = 0
        for s in self._summaries:
            if needle and needle not in str(s.path).lower():
                continue
            if self.current is not None and s.path == self.current:
                cursor_row = table.row_count
            recorded = s.start_time or datetime.fromtimestamp(s.mtime).strftime(
                "%Y-%m-%d %H:%M"
            )
            empty = not s.frames
            name = ("\u2605 " if s.path in self.recent else "  ") + s.path.name
            cells = [
                name,
                _short_dir(s.path.parent),
                recorded,
                "empty" if empty else format_trace_time(s.duration_s or 0.0),
                "" if empty else f"{s.frames:,}",
                f"{s.size / 1024:,.0f} KB",
            ]
            style = "#556070" if empty else ""
            table.add_row(*(Text(c, style=style) for c in cells), key=str(s.path))
        if table.row_count:
            table.move_cursor(row=cursor_row)
        folders = ", ".join(_short_dir(d) for d in self.search_dirs)
        recent = "  \u2605 recently opened" if self.recent else ""
        self._hint(
            f"{table.row_count} trace(s) in {folders}{recent}\n"
            "[b]Enter[/] load  [b]↓[/] list  [b]Esc[/] cancel"
        )

    def _hint(self, text: str) -> None:
        self.query_one("#tp-hint", Static).update(text)

    def _choose(self, path: Path | None) -> None:
        """Dismiss with ``path`` unless it's missing or holds no frames."""
        if path is None:
            self._hint("[bold red]No trace selected.[/]")
        elif str(path) in self._empty:
            self._hint(f"[bold red]{path.name} contains no CAN frames.[/]")
        else:
            self.dismiss(path)

    def _selected(self) -> Path | None:
        table = self.query_one("#tp-table", DataTable)
        if not table.row_count:
            return None
        row_key, _ = table.coordinate_to_cell_key(table.cursor_coordinate)
        return Path(row_key.value)

    # ── events ────────────────────────────────────────────────────────────

    def on_input_changed(self, event: Input.Changed) -> None:
        # Paths are resolved on Enter; plain text filters the list live.
        if "/" not in event.value:
            self._fill(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = clean_path_input(event.value)
        if text and ("/" in text or text.startswith("~")):
            p = Path(text).expanduser()
            if p.is_file():
                self.dismiss(p)
                return
            if p.is_dir():
                self.search_dirs = [p.resolve()]
                event.input.value = ""
                self._scan()
                return
            self._hint(f"[bold red]Not found:[/] {text}")
            return
        if self.query_one("#tp-table", DataTable).row_count:
            self._choose(self._selected())

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._choose(Path(event.row_key.value))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "tp-load":
            self._choose(self._selected())
        elif event.button.id == "tp-live":
            self.dismiss(LIVE_CAN)
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_focus_table(self) -> None:
        self.query_one("#tp-table", DataTable).focus()
