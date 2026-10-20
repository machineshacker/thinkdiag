"""CDCM (climate module) PTC "HV missing" latch: detection and reset protocol.

From the firmware reverse engineering in cdcm/docs/CDCM_firmware.md (CDCM SW 0x0F).
The CDCM latches PTCHVMissing in its internal EEPROM (byte 0x0A) and keeps sending
PTC_FuelCutOff = "Terminate Fuel", so the BMS opens the contactors and reports
"PTC Heater Fault".  The only way to clear the latch over CAN is a KWP2000
ClearDiagnosticInformation request on 0x776; the BMS fault is then cleared with
the BMS reset (0x61E -> 0x61F ack).
"""

from think_diag.bms_codes import EDL_DATA00_ID

CDCM_DIAG_REQ_ID = 0x776   # Diagnostic_CDCM
CDCM_DIAG_RESP_ID = 0x77E  # CDCM diagnostic response
CDCM_PTC_ID = 0x045        # CDCM_PTC
CDCM_ERROR_ID = 0x409      # CDCM_Error

# KWP2000 ClearDiagnosticInformation, all groups.  The firmware only accepts
# exactly 03 14 FF 00 (bytes 4..7 are ignored).
CDCM_RESET_DATA = bytes([0x03, 0x14, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00])
# Positive response: EEPROM latch cleared.
CDCM_RESET_ACK_PREFIX = bytes([0x03, 0x54, 0xFF, 0x00])
# Negative responses are 03 7F <sid> 22 (conditionsNotCorrect).
KWP_NEGATIVE_RESPONSE = 0x7F

# PTC_FuelCutOff value that makes the BMS open the contactors.
FUEL_CUTOFF_TERMINATE = 1
# BMS_Contactor_Conditions_Code caused by the CDCM latch: PTC Heater Fault (S).
BMS_PTC_CONTACTOR_CODE = 43


def _as_int(value: object) -> int | None:
    """Raw integer of a decoded signal (cantools may return a NamedSignalValue)."""
    value = getattr(value, "value", value)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_cdcm_reset_response(data: bytes) -> bool | None:
    """Classify a 0x77E frame: True = latch cleared, False = rejected, None = unrelated."""
    data = bytes(data)
    if data[:4] == CDCM_RESET_ACK_PREFIX:
        return True
    if len(data) >= 2 and data[1] == KWP_NEGATIVE_RESPONSE:
        return False
    return None


def cdcm_fault_reasons(
    snapshot: dict[int, tuple[str, dict[str, object]]],
) -> list[str]:
    """Return why a CDCM reset is needed, from the latest decoded frames (empty = none)."""
    reasons = []
    error = snapshot.get(CDCM_ERROR_ID)
    if error is not None and _as_int(error[1].get("PTCHVMissing")) == 1:
        reasons.append("CDCM_Error: PTCHVMissing latched (EEPROM 0x0A)")
    ptc = snapshot.get(CDCM_PTC_ID)
    if ptc is not None and _as_int(ptc[1].get("PTC_FuelCutOff")) == FUEL_CUTOFF_TERMINATE:
        reasons.append("CDCM_PTC: PTC_FuelCutOff = Terminate Fuel")
    edl = snapshot.get(EDL_DATA00_ID)
    if edl is not None:
        if _as_int(edl[1].get("BMS_Contactor_Conditions_Code")) == BMS_PTC_CONTACTOR_CODE:
            reasons.append("BMS: Contactor Conditions 43 — PTC Heater Fault")
    return reasons
