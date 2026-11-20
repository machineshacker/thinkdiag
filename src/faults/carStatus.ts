/**
 * Whether the car is in fault mode, and why, from the latest frames.
 *
 * Fault mode = the BMS is holding the contactors open for a fault it
 * categorises (Service or Key Cycle), or needs a service reset, or the CDCM
 * PTC "HV missing" latch is set.  Other non-zero contactor codes (start-up
 * states like "All Internal Slave Data Not Received") are shown but don't
 * count as fault mode.
 */

import type { Dbc } from "../can/dbc";
import {
  decodeContactorCode,
  decodeErrReason,
  EDL_DATA00_ID,
  isKeyCycleFault,
  isServiceErrReason,
  isServiceFault,
  needsBmsReset,
} from "./bmsCodes";
import { cdcmFaultReasons, type FrameLookup } from "./cdcm";

export type FaultCategory = "ok" | "service" | "key-cycle" | "other";

export interface BmsCode {
  code: number;
  description: string;
  category: FaultCategory;
}

export interface CarFaultState {
  /** EDL_Data00 (0x610) seen at all. */
  haveBms: boolean;
  contactor: BmsCode | null;
  errReason: BmsCode | null;
  /** Service Category Fault: only the BMS reset (0x61E) clears it. */
  needsBmsReset: boolean;
  /** Reasons the CDCM PTC latch needs clearing (empty = none). */
  cdcmReasons: string[];
  faultMode: boolean;
}

function contactorCategory(code: number): FaultCategory {
  if (code === 0) return "ok";
  if (isServiceFault(code)) return "service";
  if (isKeyCycleFault(code)) return "key-cycle";
  return "other";
}

function errCategory(code: number): FaultCategory {
  if (code === 0) return "ok";
  return isServiceErrReason(code) ? "service" : "other";
}

export function carFaultState(dbc: Dbc, frame: FrameLookup): CarFaultState {
  const edl = frame(EDL_DATA00_ID);
  const contactorCode = edl ? dbc.raw(EDL_DATA00_ID, edl, "BMS_Contactor_Conditions_Code") : null;
  const errCode = edl ? dbc.raw(EDL_DATA00_ID, edl, "BMS_Highest_Err_Reason") : null;

  const contactor =
    contactorCode === null
      ? null
      : {
          code: contactorCode,
          description: decodeContactorCode(contactorCode),
          category: contactorCategory(contactorCode),
        };
  const errReason =
    errCode === null
      ? null
      : { code: errCode, description: decodeErrReason(errCode), category: errCategory(errCode) };

  const needsReset = needsBmsReset(contactorCode, errCode);
  const cdcmReasons = cdcmFaultReasons(dbc, frame);
  const faultMode =
    needsReset ||
    cdcmReasons.length > 0 ||
    contactor?.category === "service" ||
    contactor?.category === "key-cycle";

  return {
    haveBms: edl !== undefined,
    contactor,
    errReason,
    needsBmsReset: needsReset,
    cdcmReasons,
    faultMode,
  };
}
