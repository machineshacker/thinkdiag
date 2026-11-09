import { describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import dbcJson from "../generated/thinkcan.json";
import {
  CHART_GROUPS,
  GAUGE_STALE_AFTER_S,
  gaugeModel,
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
    }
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

  it("clamps regen/charging current to 100% reserve", () => {
    expect(gaugeModel(gauge("sys_current"), -20, 0).value).toBe(100);
  });

  it("reads a reversed scale (DOD) right to left", () => {
    const g = gauge("sys_dod");
    expect(gaugeModel(g, 100, 0).frac).toBe(0);
    expect(gaugeModel(g, 0, 0).frac).toBe(1);
    expect(gaugeModel(g, 85, 0).level).toBe("warn");
    expect(gaugeModel(g, 95, 0).level).toBe("crit");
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
  it("performance is exactly the six gauge signals, in gauge order", () => {
    const perf = CHART_GROUPS.find((g) => g.id === "performance")!;
    expect(graphableSignals(dbc, perf).map((s) => s.signal)).toEqual(
      PERFORMANCE_GAUGES.map((g) => g.signal),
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
