import { describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import dbcJson from "../generated/thinkcan.json";
import {
  CHART_GROUPS,
  GAUGE_STALE_AFTER_S,
  gaugeModel,
  gaugeRaw,
  gaugeZeroReason,
  gaugeZoneLevel,
  graphableSignals,
  PERFORMANCE_GAUGES,
  type Zone,
} from "./config";

const dbc = new Dbc(dbcJson as DbcJson);
const gauge = (signal: string) => PERFORMANCE_GAUGES.find((g) => g.signal === signal)!;

describe("gaugeZoneLevel (port of gauge_zone_level)", () => {
  const zones: Zone[] = [
    [null, 10, "crit"],
    [10, 25, "warn"],
    [90, null, "warn"],
  ];
  it("matches the TUI cases", () => {
    expect(gaugeZoneLevel(5, zones)).toBe("crit");
    expect(gaugeZoneLevel(10, zones)).toBe("warn");
    expect(gaugeZoneLevel(50, zones)).toBeNull();
    expect(gaugeZoneLevel(95, zones)).toBe("warn");
    expect(gaugeZoneLevel(null, zones)).toBeNull();
    expect(gaugeZoneLevel(5, undefined)).toBeNull();
  });

  it("lets crit win over an overlapping warn", () => {
    expect(
      gaugeZoneLevel(5, [
        [0, 10, "warn"],
        [0, 10, "crit"],
      ]),
    ).toBe("crit");
  });
});

describe("gauge config", () => {
  it("points every gauge at a real DBC signal", () => {
    for (const g of PERFORMANCE_GAUGES) {
      expect(dbc.signal(g.frameId, g.signal), g.signal).toBeDefined();
      if (g.multiplyBy) {
        expect(dbc.signal(g.frameId, g.multiplyBy.signal), g.multiplyBy.signal).toBeDefined();
      }
    }
  });
});

describe("gaugeRaw", () => {
  it("reads the signal as-is for plain gauges", () => {
    expect(gaugeRaw(gauge("SLI_Voltage"), { SLI_Voltage: 13.8 })).toEqual({ raw: 13.8 });
    expect(gaugeRaw(gauge("SLI_Voltage"), {})).toEqual({ raw: null });
    expect(gaugeRaw(gauge("SLI_Voltage"), undefined)).toEqual({ raw: null });
  });

  it("Charge Power is nominal power × available percentage", () => {
    const g = gauge("ChargerNominalPower");
    expect(g.label).toBe("Charge Power");
    const r = gaugeRaw(g, { ChargerNominalPower: 3060, ChargerAvailablePowerPercentage: 45 });
    expect(r.raw).toBeCloseTo(1377);
    expect(r.secondary).toBe("45% of 3060 W");
    expect(gaugeRaw(g, { ChargerNominalPower: 3060 }).raw).toBeNull();
  });

  it("Charger Temp lists charger in and out temperatures under the readout", () => {
    const g = gauge("ChargerOutTemperature");
    expect(gaugeRaw(g, { ChargerOutTemperature: 29 }).secondary).toBe("IN – · OUT 29 °C");
  });

  it("decodes Charge Power and Charger Temp from a real 0x354 frame", () => {
    const data = Uint8Array.from([0x01, 0x23, 0x1d, 0x00, 0x6a, 0x0b, 0xf4, 0x5a]);
    const signals = dbc.decode(0x354, data)!.signals;
    expect(signals.ChargerOutTemperature).toBe(29);
    expect(gaugeRaw(gauge("ChargerOutTemperature"), signals)).toEqual({
      raw: 29,
      secondary: "IN 35 °C · OUT 29 °C",
    });
    expect(gaugeRaw(gauge("ChargerNominalPower"), signals).raw).toBeCloseTo(3060 * 0.45);
  });
});

describe("gaugeModel", () => {
  it("turns current into power reserve (0 A → 100%, max amps → 0%)", () => {
    const g = gauge("sys_current");
    expect(gaugeModel(g, 0, 0).value).toBe(100);
    expect(gaugeModel(g, 73.5, 0).value).toBe(0);
    expect(gaugeModel(g, 36.75, 0).value).toBeCloseTo(50);
    expect(gaugeModel(g, 36.75, 0).secondary).toBe("36.8 A");
  });

  it("reads charging/regen current above 100%, capped at 120%", () => {
    const g = gauge("sys_current");
    expect(g.vmax).toBe(120);
    expect(gaugeModel(g, -7.35, 0).value).toBeCloseTo(110);
    expect(gaugeModel(g, -14.7, 0).value).toBeCloseTo(120);
    expect(gaugeModel(g, -40, 0).value).toBe(120);
    expect(gaugeModel(g, -40, 0).outOfRange).toBeNull();
    expect(gaugeModel(g, 100, 0).value).toBe(0);
  });

  it("locks power reserve to 0% on a BMS general error or a disabled vehicle", () => {
    const g = gauge("sys_current");
    const frames = new Map<number, Uint8Array>();
    const reason = (cfg = g) => gaugeZeroReason(cfg, (id) => {
      const d = frames.get(id);
      return d && dbc.decode(id, d)!.signals;
    });

    // Healthy: no error, vehicle enabled (or waiting, as while charging).
    frames.set(0x302, new Uint8Array(8));
    frames.set(0x251, Uint8Array.from([0x40, 0, 0, 0, 0, 0, 0, 0]));
    expect(dbc.decode(0x251, frames.get(0x251)!)!.signals.VehicleStatus).toBe("Enabled");
    expect(reason()).toBeNull();
    frames.set(0x251, new Uint8Array(8));
    expect(dbc.decode(0x251, frames.get(0x251)!)!.signals.VehicleStatus).toBe("Wait");
    expect(reason()).toBeNull();

    frames.set(0x302, Uint8Array.from([0x01, 0, 0, 0, 0, 0, 0, 0]));
    expect(dbc.decode(0x302, frames.get(0x302)!)!.signals.sys_errGeneral).toBe("General error active");
    expect(reason()).toBe("BMS general error");

    frames.set(0x251, Uint8Array.from([0x80, 0, 0, 0, 0, 0, 0, 0]));
    expect(dbc.decode(0x251, frames.get(0x251)!)!.signals.VehicleStatus).toBe("Disabled");
    expect(reason()).toBe("BMS general error · Vehicle disabled");
    expect(reason(gauge("sys_voltage"))).toBeNull();

    frames.clear();
    expect(reason()).toBeNull();

    const m = gaugeModel(g, 0.2, 0, "", "BMS general error");
    expect(m.value).toBe(0);
    expect(m.level).toBe("crit");
    expect(m.secondary).toBe("BMS general error · 0.2 A");
    expect(gaugeModel(g, null, 0, "", "Vehicle disabled").value).toBe(0);
  });

  it("shows depth of discharge as state of charge (100 − DOD)", () => {
    const g = gauge("sys_dod");
    expect(g.label).toBe("State of Charge");
    expect(gaugeModel(g, 31, 0).value).toBe(69);
    expect(gaugeModel(g, 100, 0).frac).toBe(0);
    expect(gaugeModel(g, 0, 0).frac).toBe(1);
    expect(gaugeModel(g, 85, 0).level).toBe("warn");
    expect(gaugeModel(g, 95, 0).level).toBe("crit");
    expect(gaugeModel(g, 50, 0).level).toBeNull();
  });

  it("flags out-of-range values as at least a warning and clamps the needle", () => {
    const m = gaugeModel(gauge("VehicleSpeed"), 160, 0);
    expect(m.outOfRange).toBe("above");
    expect(m.frac).toBe(1);
    expect(m.level).toBe("warn");
    // A crit zone still wins over the out-of-range warning.
    expect(gaugeModel(gauge("sys_voltage"), 200, 0).level).toBe("crit");
  });

  it("goes stale after GAUGE_STALE_AFTER_S", () => {
    const g = gauge("sys_voltage");
    expect(gaugeModel(g, 350, GAUGE_STALE_AFTER_S - 0.1).stale).toBe(false);
    const m = gaugeModel(g, 350, GAUGE_STALE_AFTER_S + 1);
    expect(m.stale).toBe(true);
    expect(m.ageS).toBeCloseTo(GAUGE_STALE_AFTER_S + 1);
  });

  it("shows nothing without a value", () => {
    const m = gaugeModel(gauge("sys_voltage"), null, null);
    expect([m.value, m.frac, m.level, m.stale]).toEqual([null, null, null, false]);
  });
});

describe("graphableSignals", () => {
  it("performance is exactly the gauge signals (plus multipliers), in gauge order", () => {
    const perf = CHART_GROUPS.find((g) => g.id === "performance")!;
    expect(graphableSignals(dbc, perf).map((s) => s.signal)).toEqual(
      PERFORMANCE_GAUGES.flatMap((g) => (g.multiplyBy ? [g.signal, g.multiplyBy.signal] : [g.signal])),
    );
  });

  it("charge/discharge skips enums, 1-bit flags and 0x306", () => {
    const charge = CHART_GROUPS.find((g) => g.id === "charge")!;
    const sigs = graphableSignals(dbc, charge);
    expect(sigs.length).toBeGreaterThan(5);
    expect(sigs.some((s) => s.frameId === 0x306)).toBe(false);
    for (const s of sigs) {
      const def = dbc.signal(s.frameId, s.signal)!;
      expect(def.choices).toBeNull();
      expect(def.length).toBeGreaterThan(1);
    }
    // Sorted by frame ID
    const ids = sigs.map((s) => s.frameId);
    expect(ids).toEqual([...ids].sort((a, b) => a - b));
  });

  it("defaults resolve to real signals in every group", () => {
    for (const g of CHART_GROUPS) {
      const names = graphableSignals(dbc, g).map((s) => s.signal);
      for (const d of g.defaults) expect(names, `${g.id}:${d}`).toContain(d);
    }
  });
});
