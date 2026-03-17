"""CAN bus trace parsing and decoding for Think City EV."""

import re
from importlib import resources
from pathlib import Path
from typing import NamedTuple

import cantools


class TrcMessage(NamedTuple):
    """A parsed PCAN-View .trc trace line."""

    msg_num: int
    time_ms: float
    direction: str
    can_id: int
    dlc: int
    data: bytes


def find_dbc(dbc_path: str | None = None) -> Path:
    """Find the ThinkCAN.dbc file.

    Searches: explicit path > doc/ThinkCAN.dbc relative to project root.
    """
    if dbc_path:
        p = Path(dbc_path)
        if p.exists():
            return p
        raise FileNotFoundError(f"DBC file not found: {dbc_path}")

    # Walk up from this file to find the project root (where doc/ lives)
    current = Path(__file__).resolve().parent
    for _ in range(5):
        candidate = current / "doc" / "ThinkCAN.dbc"
        if candidate.exists():
            return candidate
        current = current.parent

    raise FileNotFoundError(
        "Cannot find ThinkCAN.dbc. Use --dbc to specify the path."
    )


def load_dbc(dbc_path: str | None = None) -> cantools.database.Database:
    """Load and return the DBC database."""
    path = find_dbc(dbc_path)
    return cantools.database.load_file(str(path), strict=False)


def parse_trc_line(line: str) -> TrcMessage | None:
    """Parse a single PCAN-View .trc v1.1 line.

    Returns a TrcMessage or None if the line is not a data line.
    """
    line = line.strip()
    if not line or line.startswith(";"):
        return None

    m = re.match(
        r"\s*(\d+)\)\s+([\d.]+)\s+(Rx|Tx)\s+([0-9A-Fa-f]+)\s+(\d+)\s+((?:[0-9A-Fa-f]{2}\s*)*)",
        line,
    )
    if not m:
        return None

    return TrcMessage(
        msg_num=int(m.group(1)),
        time_ms=float(m.group(2)),
        direction=m.group(3),
        can_id=int(m.group(4), 16),
        dlc=int(m.group(5)),
        data=bytes(int(b, 16) for b in m.group(6).strip().split()),
    )


def parse_trc_file(path: str | Path) -> list[TrcMessage]:
    """Parse all data lines from a .trc file."""
    messages = []
    with open(path) as f:
        for line in f:
            msg = parse_trc_line(line)
            if msg is not None:
                messages.append(msg)
    return messages


def decode_message(
    db: cantools.database.Database, can_id: int, data: bytes
) -> tuple[str, dict[str, object]] | None:
    """Decode a CAN message. Returns (message_name, signals_dict) or None."""
    try:
        msg = db.get_message_by_frame_id(can_id)
    except KeyError:
        return None

    try:
        decoded = msg.decode(data, decode_choices=True, scaling=True)
    except Exception:
        return None

    return (msg.name, decoded)


def parse_filter_ids(filter_str: str) -> set[int]:
    """Parse a comma-separated list of CAN IDs (decimal or 0x hex)."""
    ids = set()
    for id_str in filter_str.split(","):
        ids.add(int(id_str.strip(), 0))
    return ids
