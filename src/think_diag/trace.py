"""Trace-file helpers: discovery, quick summaries and a seekable timeline."""

from __future__ import annotations

import bisect
import json
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from think_diag.can import (
    TrcMessage,
    decode_message,
    is_signal_faulted,
    parse_trc_line,
)

# Repo-relative folder holding the sample traces (doc/trc).
REPO_TRACE_DIR = Path(__file__).resolve().parents[2] / "doc" / "trc"

# Bytes read from each end of a file when summarising it.
_SUMMARY_CHUNK = 16 * 1024

_START_TIME_RE = re.compile(r";\s*Start time:\s*(.+?)(?:\.\d+)?\s*$")


@dataclass
class TraceSummary:
    """Cheap overview of a .trc file, read from its head and tail only."""

    path: Path
    size: int
    mtime: float
    frames: int | None = None
    duration_s: float | None = None
    start_time: str = ""


@dataclass
class TraceEvent:
    """A watched signal switching into its active/faulted state."""

    index: int  # position in TraceTimeline.messages
    time_s: float
    text: str


def summarize_trace(path: str | Path) -> TraceSummary:
    """Summarise a trace without parsing every line.

    Frame count comes from the last message number and duration from the
    first/last time offsets, so even multi-megabyte files are instant.
    """
    path = Path(path)
    st = path.stat()
    summary = TraceSummary(path=path, size=st.st_size, mtime=st.st_mtime)
    try:
        with open(path, "rb") as f:
            head = f.read(_SUMMARY_CHUNK).decode("latin-1")
            f.seek(max(0, st.st_size - _SUMMARY_CHUNK))
            tail = f.read().decode("latin-1")
    except OSError:
        return summary

    first = None
    for line in head.splitlines():
        if not summary.start_time:
            m = _START_TIME_RE.match(line)
            if m:
                summary.start_time = m.group(1)
        if first is None:
            first = parse_trc_line(line)
    last = None
    for line in reversed(tail.splitlines()):
        last = parse_trc_line(line)
        if last is not None:
            break
    if first is not None and last is not None:
        summary.frames = last.msg_num
        summary.duration_s = max(0.0, (last.time_ms - first.time_ms) / 1000.0)
    return summary


def default_trace_dirs(extra: list[Path] | None = None) -> list[Path]:
    """Folders the trace picker searches: cwd, ./doc/trc and the repo samples."""
    dirs = list(extra or []) + [Path.cwd(), Path.cwd() / "doc" / "trc", REPO_TRACE_DIR]
    seen: set[Path] = set()
    out: list[Path] = []
    for d in dirs:
        try:
            r = d.expanduser().resolve()
        except OSError:
            continue
        if r not in seen and r.is_dir():
            seen.add(r)
            out.append(r)
    return out


def find_trace_files(dirs: list[Path]) -> list[Path]:
    """All .trc files directly inside ``dirs``, newest first."""
    found: dict[Path, float] = {}
    for d in dirs:
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for p in entries:
            if p.suffix.lower() == ".trc" and p.is_file():
                found[p.resolve()] = p.stat().st_mtime
    return sorted(found, key=lambda p: (-found[p], p.name.lower()))


def recent_traces_file() -> Path:
    """Where recently opened traces are remembered (XDG config dir)."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "think-diag" / "recent.json"


def load_recent_traces() -> list[Path]:
    """Recently opened traces that still exist, most recent first."""
    try:
        raw = json.loads(recent_traces_file().read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    return [Path(p) for p in raw if isinstance(p, str) and Path(p).is_file()]


def add_recent_trace(path: str | Path, limit: int = 10) -> None:
    """Move ``path`` to the front of the recent list. Never raises."""
    path = Path(path).resolve()
    recent = [p for p in load_recent_traces() if p.resolve() != path]
    entries = [str(p) for p in [path, *recent][:limit]]
    target = recent_traces_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(entries, indent=1))
    except OSError:
        pass


def clean_path_input(text: str) -> str:
    """Normalise a typed, pasted or drag-and-dropped path.

    Terminals quote dropped files ('…' or "…") or backslash-escape spaces;
    both are undone here.
    """
    text = text.strip()
    if not text:
        return ""
    try:
        parts = shlex.split(text)
    except ValueError:
        return text
    return parts[0] if len(parts) == 1 else text


def format_trace_time(seconds: float) -> str:
    """mm:ss.s, or h:mm:ss for traces longer than an hour."""
    seconds = max(0.0, seconds)
    if seconds >= 3600:
        h, rem = divmod(int(seconds), 3600)
        m, s = divmod(rem, 60)
        return f"{h}:{m:02d}:{s:02d}"
    m, s = divmod(seconds, 60)
    return f"{int(m):02d}:{s:04.1f}"


Snapshot = dict[int, tuple[str, dict[str, object]]]


class TraceTimeline:
    """A parsed trace, decoded once, that can be queried at any instant.

    ``count`` arguments are "number of frames applied": state_at(0) is
    empty and state_at(len(messages)) is the state at the end of the trace.
    Checkpoints every ``checkpoint_every`` frames keep seeks cheap.
    """

    def __init__(self, messages: list[TrcMessage], db, checkpoint_every: int = 2000):
        self.messages = messages
        self.times = [m.time_ms / 1000.0 for m in messages]
        self.decoded = [decode_message(db, m.can_id, m.data) for m in messages]
        self._every = max(1, checkpoint_every)
        self._checkpoints: list[Snapshot] = [{}]
        state: Snapshot = {}
        for i in range(0, len(messages), self._every):
            self.apply(state, i, min(i + self._every, len(messages)))
            self._checkpoints.append(dict(state))

    def __len__(self) -> int:
        return len(self.messages)

    @property
    def start(self) -> float:
        return self.times[0] if self.times else 0.0

    @property
    def end(self) -> float:
        return self.times[-1] if self.times else 0.0

    @property
    def duration(self) -> float:
        return self.end - self.start

    def count_at(self, t: float) -> int:
        """Number of frames with a timestamp at or before ``t``."""
        return bisect.bisect_right(self.times, t)

    def apply(self, state: Snapshot, lo: int, hi: int) -> None:
        """Fold frames [lo, hi) into ``state`` in place."""
        for i in range(lo, hi):
            d = self.decoded[i]
            if d is not None:
                state[self.messages[i].can_id] = d

    def state_at(self, count: int) -> Snapshot:
        """Latest decoded value per frame ID after ``count`` frames."""
        count = max(0, min(count, len(self.messages)))
        cp = count // self._every
        state = dict(self._checkpoints[cp])
        self.apply(state, cp * self._every, count)
        return state

    def find_events(self, watch: dict[int, list[str]]) -> list[TraceEvent]:
        """Every moment a watched signal turns active (fault onset).

        A signal already active in its first frame counts as an event too,
        so a trace that starts mid-fault still has something to jump to.
        """
        active: dict[tuple[int, str], bool] = {}
        events: list[TraceEvent] = []
        for i, msg in enumerate(self.messages):
            sigs = watch.get(msg.can_id)
            if not sigs or self.decoded[i] is None:
                continue
            name, decoded = self.decoded[i]
            for sig in sigs:
                if sig not in decoded:
                    continue
                val = decoded[sig]
                on = is_signal_faulted(sig, val)
                key = (msg.can_id, sig)
                if on and not active.get(key, False):
                    events.append(TraceEvent(i, self.times[i], f"{name}.{sig} = {val}"))
                active[key] = on
        return events
