"""Write think_diag.bms_codes / cdcm constants as a fixture for the parity test.

src/faults/bmsCodes.test.ts compares the TS port against this file, so a
change on the Python side fails the web tests until the port is updated.

Usage (from the repo root, inside the .venv):
    python web/tools/export_bms_codes.py
"""

from __future__ import annotations

import json
from pathlib import Path

from think_diag import bms_codes, cdcm
from think_diag.can import BMS_RESET_ACK_DATA, BMS_RESET_ACK_ID, BMS_RESET_DATA, BMS_RESET_ID

OUT = Path(__file__).resolve().parent.parent / "test" / "golden" / "bms_codes.json"


def main() -> None:
    codes = range(0, 64)
    data = {
        "contactorConditions": {str(k): v for k, v in bms_codes.CONTACTOR_CONDITIONS.items()},
        "highestErrReason": {str(k): v for k, v in bms_codes.HIGHEST_ERR_REASON.items()},
        "serviceFault": [c for c in codes if bms_codes.is_service_fault(c)],
        "serviceErrReason": [c for c in codes if bms_codes.is_service_err_reason(c)],
        "keyCycleFault": [c for c in codes if bms_codes.is_key_cycle_fault(c)],
        "frames": {
            "bmsResetId": BMS_RESET_ID,
            "bmsResetData": BMS_RESET_DATA.hex(),
            "bmsResetAckId": BMS_RESET_ACK_ID,
            "bmsResetAckData": BMS_RESET_ACK_DATA.hex(),
            "cdcmDiagReqId": cdcm.CDCM_DIAG_REQ_ID,
            "cdcmDiagRespId": cdcm.CDCM_DIAG_RESP_ID,
            "cdcmResetData": cdcm.CDCM_RESET_DATA.hex(),
            "cdcmResetAckPrefix": cdcm.CDCM_RESET_ACK_PREFIX.hex(),
        },
    }
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
