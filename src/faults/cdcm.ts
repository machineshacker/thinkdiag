/**
 * CDCM (climate module) PTC "HV missing" latch: detection and reset protocol.
 * Ported from think_diag.cdcm; see cdcm/docs/CDCM_firmware.md (CDCM SW 0x0F).
 *
 * The CDCM latches PTCHVMissing in its internal EEPROM (byte 0x0A) and keeps
 * sending PTC_FuelCutOff = "Terminate Fuel", so the BMS opens the contactors
 * and reports "PTC Heater Fault".  The only way to clear the latch over CAN is
 * a KWP2000 ClearDiagnosticInformation request on 0x776; the BMS fault is then
 * cleared with the BMS reset (0x61E -> 0x61F ack).
 */

import type { Dbc } from "../can/dbc";
import { EDL_DATA00_ID } from "./bmsCodes";

export const CDCM_DIAG_REQ_ID = 0x776; // Diagnostic_CDCM
export const CDCM_DIAG_RESP_ID = 0x77e; // CDCM diagnostic response
export const CDCM_PTC_ID = 0x045; // CDCM_PTC
export const CDCM_ERROR_ID = 0x409; // CDCM_Error

/** KWP2000 ClearDiagnosticInformation, all groups.  Only 03 14 FF 00 is accepted (bytes 4..7 ignored). */
export const CDCM_RESET_DATA = Uint8Array.from([0x03, 0x14, 0xff, 0x00, 0x00, 0x00, 0x00, 0x00]);
/** Positive response: EEPROM latch cleared. */
export const CDCM_RESET_ACK_PREFIX = Uint8Array.from([0x03, 0x54, 0xff, 0x00]);
/** Negative responses are 03 7F <sid> 22 (conditionsNotCorrect). */
export const KWP_NEGATIVE_RESPONSE = 0x7f;

/** PTC_FuelCutOff value that makes the BMS open the contactors. */
export const FUEL_CUTOFF_TERMINATE = 1;
/** BMS_Contactor_Conditions_Code caused by the CDCM latch: PTC Heater Fault (S). */
export const BMS_PTC_CONTACTOR_CODE = 43;

/** Seconds to wait for the 0x77E and 0x61F replies during a reset. */
export const RESET_TIMEOUT_S = 3;

/** Classify a 0x77E frame: true = latch cleared, false = rejected, null = unrelated. */
export function parseCdcmResetResponse(data: Uint8Array): boolean | null {
  if (CDCM_RESET_ACK_PREFIX.every((b, i) => data[i] === b)) return true;
  if (data.length >= 2 && data[1] === KWP_NEGATIVE_RESPONSE) return false;
  return null;
}

/** Latest raw frame bytes by ID (the store's view of the bus). */
export type FrameLookup = (id: number) => Uint8Array | undefined;

/** Why a CDCM reset is needed, from the latest frames (empty = none). Port of cdcm_fault_reasons. */
export function cdcmFaultReasons(dbc: Dbc, frame: FrameLookup): string[] {
  const reasons: string[] = [];
  const raw = (id: number, signal: string) => {
    const data = frame(id);
    return data ? dbc.raw(id, data, signal) : null;
  };
  if (raw(CDCM_ERROR_ID, "PTCHVMissing") === 1) {
    reasons.push("CDCM_Error: PTCHVMissing latched (EEPROM 0x0A)");
  }
  if (raw(CDCM_PTC_ID, "PTC_FuelCutOff") === FUEL_CUTOFF_TERMINATE) {
    reasons.push("CDCM_PTC: PTC_FuelCutOff = Terminate Fuel");
  }
  if (raw(EDL_DATA00_ID, "BMS_Contactor_Conditions_Code") === BMS_PTC_CONTACTOR_CODE) {
    reasons.push("BMS: Contactor Conditions 43 — PTC Heater Fault");
  }
  return reasons;
}
