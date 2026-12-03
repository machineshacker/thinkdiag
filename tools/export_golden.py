"""Decode trace files with cantools and write golden fixtures for vitest.

The TS decoder's parity test (src/can/dbc.test.ts) checks every decoded
frame against these fixtures, so a divergence from the Python TUI shows up
as a test failure.

Usage (from the repo root, inside the .venv):
    python web/tools/export_golden.py
"""

from __future__ import annotations

import json
from pathlib import Path

from think_diag.can import decode_message, load_dbc, parse_trc_file

WEB_DIR = Path(__file__).resolve().parent.parent
TRC_DIR = WEB_DIR / "trc"
OUT_DIR = WEB_DIR / "test" / "golden"

# Recordings made with think-diag itself. Together they cover start-up, a
# PTC-latched car, a CDCM reset that cleared it, idle and L1 charging
# (signed, scaled pack current), every message the car emits in those states.
TRACES = {
    "cdcm_reset_nohv": "think-diag-20261202-140652-CDCM-reset-noHV.trc",
    "cdcm_reset_success": "think-diag-CDCM-reset-success.trc",
    "charging": "think-diag-L1-Charging.trc",
    "idle": "think-diag-20260615-092928.trc",
}
# Cap per-trace fixture size; a drive cycle has tens of thousands of unique frames.
MAX_FRAMES = 1500


def main() -> None:
    db = load_dbc()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for key, filename in TRACES.items():
        frames = []
        seen: set[tuple[int, bytes]] = set()
        for msg in parse_trc_file(TRC_DIR / filename):
            # Repeated frames add bytes, not coverage.
            if (msg.can_id, msg.data) in seen:
                continue
            seen.add((msg.can_id, msg.data))
            if len(frames) >= MAX_FRAMES:
                break
            decoded = decode_message(db, msg.can_id, msg.data)
            frames.append({
                "id": msg.can_id,
                "data": msg.data.hex(),
                "decoded": None if decoded is None else {
                    "name": decoded[0],
                    # NamedSignalValue (choice labels) -> str; numbers stay numbers
                    "signals": {
                        k: (v if isinstance(v, (int, float)) else str(v))
                        for k, v in decoded[1].items()
                    },
                },
            })
        out = OUT_DIR / f"{key}.json"
        out.write_text(json.dumps({"trace": Path(filename).name, "frames": frames}) + "\n")
        print(f"Wrote {len(frames)} unique frames to {out}")


if __name__ == "__main__":
    main()
