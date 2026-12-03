import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import { parseTrc } from "../can/trc";
import dbcJson from "../generated/thinkcan.json";
import { carFaultState } from "./carStatus";
import { cdcmFaultReasons } from "./cdcm";

const dbc = new Dbc(dbcJson as DbcJson);

const PTC_LATCHED = "think-diag-20261202-140652-CDCM-reset-noHV.trc";
const RESET_OK = "think-diag-CDCM-reset-success.trc";
const CHARGING = "think-diag-L1-Charging.trc";

const frames = (name: string) =>
  parseTrc(readFileSync(join(__dirname, "../../trc", name), "utf8"));

/** Latest frame per ID at the end of a trace. */
function endOfTrace(name: string): (id: number) => Uint8Array | undefined {
  const latest = new Map<number, Uint8Array>();
  for (const f of frames(name)) latest.set(f.id, f.data);
  return (id) => latest.get(id);
}

/** EDL_Data00 (0x610) carrying only a contactor conditions code. */
function contactorCode(code: number): (id: number) => Uint8Array | undefined {
  const data = new Uint8Array(8);
  // BMS_Contactor_Conditions_Code: big-endian start 55, 8 bits -> byte 6
  data[6] = code;
  return (id) => (id === 0x610 ? data : undefined);
}

describe("cdcmFaultReasons (port of cdcm_fault_reasons)", () => {
  it("finds all three reasons on the PTC-latched car, as the Python side does", () => {
    expect(cdcmFaultReasons(dbc, endOfTrace(PTC_LATCHED))).toEqual([
      "CDCM_Error: PTCHVMissing latched (EEPROM 0x0A)",
      "CDCM_PTC: PTC_FuelCutOff = Terminate Fuel",
      "BMS: Contactor Conditions 43 — PTC Heater Fault",
    ]);
  });

  it("finds none on a healthy car or with no frames", () => {
    expect(cdcmFaultReasons(dbc, endOfTrace(CHARGING))).toEqual([]);
    expect(cdcmFaultReasons(dbc, () => undefined)).toEqual([]);
  });
});

describe("carFaultState", () => {
  it("PTC heater latch: fault mode, service fault, CDCM reasons", () => {
    const s = carFaultState(dbc, endOfTrace(PTC_LATCHED));
    expect(s.faultMode).toBe(true);
    expect(s.needsBmsReset).toBe(true);
    expect(s.contactor).toEqual({ code: 43, description: "PTC Heater Fault (S)", category: "service" });
    expect(s.errReason?.code).toBe(5);
    expect(s.cdcmReasons).toHaveLength(3);
  });

  it("CDCM reset trace: PTC latch during the trace, cleared by the end", () => {
    const latest = new Map<number, Uint8Array>();
    const codes = new Set<number>();
    for (const f of frames(RESET_OK)) {
      latest.set(f.id, f.data);
      if (f.id === 0x610) codes.add(carFaultState(dbc, (id) => latest.get(id)).contactor!.code);
    }
    expect(codes).toContain(43);
    const end = carFaultState(dbc, (id) => latest.get(id));
    expect(end.faultMode).toBe(false);
    expect(end.contactor?.category).toBe("ok");
    expect(end.cdcmReasons).toEqual([]);
  });

  it("extreme cell undervoltage (39): fault mode via service fault, no CDCM reset", () => {
    const s = carFaultState(dbc, contactorCode(39));
    expect(s.faultMode).toBe(true);
    expect(s.contactor?.category).toBe("service");
    expect(s.needsBmsReset).toBe(true);
    expect(s.cdcmReasons).toEqual([]);
  });

  it("key-cycle fault (1): fault mode, but no reset needed", () => {
    const s = carFaultState(dbc, contactorCode(1));
    expect(s.faultMode).toBe(true);
    expect(s.contactor?.category).toBe("key-cycle");
    expect(s.needsBmsReset).toBe(false);
  });

  it("healthy charging car: not in fault mode", () => {
    const s = carFaultState(dbc, endOfTrace(CHARGING));
    expect(s.faultMode).toBe(false);
    expect(s.contactor?.category).toBe("ok");
  });

  it("no BMS frames: no data, not fault mode", () => {
    const s = carFaultState(dbc, () => undefined);
    expect([s.haveBms, s.faultMode, s.contactor]).toEqual([false, false, null]);
  });

  it("a start-up state (2, slave data) is shown but isn't fault mode", () => {
    expect(dbcJson.messages.find((m) => m.id === 0x610)).toBeDefined();
    const s = carFaultState(dbc, contactorCode(2));
    expect(s.contactor).toMatchObject({ code: 2, category: "other" });
    expect(s.faultMode).toBe(false);
  });
});
