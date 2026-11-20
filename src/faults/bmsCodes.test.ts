import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { hexBytes } from "../can/format";
import {
  BMS_RESET_ACK_DATA,
  BMS_RESET_ACK_ID,
  BMS_RESET_DATA,
  BMS_RESET_ID,
  CONTACTOR_CONDITIONS,
  decodeContactorCode,
  decodeErrReason,
  HIGHEST_ERR_REASON,
  isKeyCycleFault,
  isServiceErrReason,
  isServiceFault,
  needsBmsReset,
} from "./bmsCodes";
import {
  CDCM_DIAG_REQ_ID,
  CDCM_DIAG_RESP_ID,
  CDCM_RESET_ACK_PREFIX,
  CDCM_RESET_DATA,
  parseCdcmResetResponse,
} from "./cdcm";

// Written by tools/export_bms_codes.py from think_diag.bms_codes / cdcm.
const golden = JSON.parse(
  readFileSync(join(__dirname, "../../test/golden/bms_codes.json"), "utf8"),
) as {
  contactorConditions: Record<string, string>;
  highestErrReason: Record<string, string>;
  serviceFault: number[];
  serviceErrReason: number[];
  keyCycleFault: number[];
  frames: Record<string, number | string>;
};
const hex = (b: Uint8Array) => hexBytes(b).replace(/ /g, "").toLowerCase();
const codes = Array.from({ length: 64 }, (_, i) => i);

describe("parity with think_diag.bms_codes / cdcm", () => {
  it("has identical code tables", () => {
    expect(Object.fromEntries([...CONTACTOR_CONDITIONS].map(([k, v]) => [String(k), v]))).toEqual(
      golden.contactorConditions,
    );
    expect(Object.fromEntries([...HIGHEST_ERR_REASON].map(([k, v]) => [String(k), v]))).toEqual(
      golden.highestErrReason,
    );
  });

  it("classifies codes identically", () => {
    expect(codes.filter(isServiceFault)).toEqual(golden.serviceFault);
    expect(codes.filter(isServiceErrReason)).toEqual(golden.serviceErrReason);
    expect(codes.filter(isKeyCycleFault)).toEqual(golden.keyCycleFault);
  });

  it("sends and expects the same frames", () => {
    const f = golden.frames;
    expect(BMS_RESET_ID).toBe(f.bmsResetId);
    expect(hex(BMS_RESET_DATA)).toBe(f.bmsResetData);
    expect(BMS_RESET_ACK_ID).toBe(f.bmsResetAckId);
    expect(hex(BMS_RESET_ACK_DATA)).toBe(f.bmsResetAckData);
    expect(CDCM_DIAG_REQ_ID).toBe(f.cdcmDiagReqId);
    expect(CDCM_DIAG_RESP_ID).toBe(f.cdcmDiagRespId);
    expect(hex(CDCM_RESET_DATA)).toBe(f.cdcmResetData);
    expect(hex(CDCM_RESET_ACK_PREFIX)).toBe(f.cdcmResetAckPrefix);
  });
});

// Ported from tests/test_bms_codes.py
describe("bms codes", () => {
  it("decodes", () => {
    expect(decodeContactorCode(0)).toBe("Conditions OK");
    expect(decodeContactorCode(3)).toContain("Cell Over Voltage");
    expect(decodeContactorCode(999)).toContain("Unknown");
    expect(decodeErrReason(0)).toBe("No Error");
    expect(decodeErrReason(17)).toContain("Cell Under Voltage");
    expect(decodeErrReason(999)).toContain("Unknown");
  });

  it("needsBmsReset", () => {
    expect(needsBmsReset(24, 0)).toBe(true);
    expect(needsBmsReset(0, 47)).toBe(true);
    expect(needsBmsReset(0, 0)).toBe(false);
    expect(needsBmsReset(3, 0)).toBe(false);
    expect(needsBmsReset(null, null)).toBe(false);
  });
});

// Ported from tests/test_cdcm.py
describe("parseCdcmResetResponse", () => {
  const b = (...x: number[]) => Uint8Array.from(x);
  it("classifies 0x77E replies", () => {
    expect(parseCdcmResetResponse(b(0x03, 0x54, 0xff, 0x00, 0, 0, 0, 0))).toBe(true);
    expect(parseCdcmResetResponse(b(0x03, 0x7f, 0x14, 0x22, 0, 0, 0, 0))).toBe(false);
    expect(parseCdcmResetResponse(b(0x02, 0x50, 0x01, 0, 0, 0, 0, 0))).toBeNull();
  });
});
