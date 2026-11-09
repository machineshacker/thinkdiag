"""Export ThinkCAN.dbc to JSON for the web app.

The browser has no cantools, so the DBC is flattened at build time into a
plain JSON file that src/can/dbc.ts decodes against.  Fault and warning
signal maps are computed here with the same Python functions the TUI uses,
so both front ends agree on what counts as a fault.

Usage (from the repo root, inside the .venv):
    python web/tools/export_dbc.py [--dbc doc/ThinkCAN.dbc] [--out web/src/generated/thinkcan.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from think_diag.can import find_fault_signals, find_warning_signals, load_dbc

WEB_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUT = WEB_DIR / "src" / "generated" / "thinkcan.json"


def _num(x: float | int | None) -> float | int | None:
    """Keep ints as ints so the JSON stays compact and exact."""
    if x is None:
        return None
    if isinstance(x, float) and x.is_integer():
        return int(x)
    return x


def export(dbc_path: str | None) -> dict:
    db = load_dbc(dbc_path)
    messages = []
    for msg in sorted(db.messages, key=lambda m: m.frame_id):
        signals = []
        for sig in msg.signals:
            if sig.is_multiplexer or sig.multiplexer_ids or sig.is_float:
                raise SystemExit(
                    f"{msg.name}.{sig.name}: multiplexed/float signals are not "
                    "supported by the web decoder yet"
                )
            signals.append({
                "name": sig.name,
                "start": sig.start,
                "length": sig.length,
                "bigEndian": sig.byte_order == "big_endian",
                "signed": sig.is_signed,
                "scale": _num(sig.scale),
                "offset": _num(sig.offset),
                "min": _num(sig.minimum),
                "max": _num(sig.maximum),
                "unit": sig.unit or "",
                "choices": (
                    {str(int(k)): str(v) for k, v in sig.choices.items()}
                    if sig.choices else None
                ),
            })
        messages.append({
            "id": msg.frame_id,
            "name": msg.name,
            "length": msg.length,
            "extended": msg.is_extended_frame,
            "senders": list(msg.senders),
            "signals": signals,
        })
    return {
        "source": Path(dbc_path).name if dbc_path else "ThinkCAN.dbc",
        "messages": messages,
        "faultSignals": {str(k): v for k, v in sorted(find_fault_signals(db).items())},
        "warningSignals": {str(k): v for k, v in sorted(find_warning_signals(db).items())},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dbc", default=None, help="DBC path (default: auto-detect)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output JSON path")
    args = parser.parse_args()

    data = export(args.dbc)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"Wrote {len(data['messages'])} messages to {out}")


if __name__ == "__main__":
    main()
