import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import { parseTrc } from "../can/trc";
import { CHART_FRAME_IDS } from "../dashboard/config";
import dbcJson from "../generated/thinkcan.json";
import { buildPanel, formatClock, timeTicks, traceChartRange } from "./panel";
import { HistoryRecorder, LIVE_THROTTLE_S } from "./recorder";
import { SignalHistory } from "./series";

describe("traceChartRange (port of _trace_chart_range)", () => {
  it("starts at the trace start when the whole trace fits", () => {
    expect(traceChartRange(100, 10, 50, 30)).toEqual([10, 110]);
  });

  it("centres on the cursor", () => {
    expect(traceChartRange(10, 0, 100, 50)).toEqual([45, 55]);
  });

  it("clamps to either end of the trace", () => {
    expect(traceChartRange(10, 0, 100, 1)).toEqual([0, 10]);
    expect(traceChartRange(10, 0, 100, 99)).toEqual([90, 100]);
  });
});

describe("buildPanel", () => {
  const ramp = SignalHistory.fromPairs(
    Array.from({ length: 101 }, (_, i) => [i / 10, 300 + i] as [number, number]),
  );

  it("is empty with no history or no samples in the window", () => {
    expect(buildPanel(undefined, 0, 10, 200, 100).empty).toBe(true);
    expect(buildPanel(ramp, 50, 60, 200, 100).empty).toBe(true);
  });

  it("puts five round ticks top-to-bottom across the plot", () => {
    const p = buildPanel(ramp, 0, 10, 200, 100);
    expect(p.empty).toBe(false);
    expect(p.ticks).toHaveLength(5);
    expect(p.ticks[0].y).toBe(100); // lowest value at the bottom
    expect(p.ticks[4].y).toBe(0);
    expect(p.lo).toBeLessThanOrEqual(300);
    expect(p.hi).toBeGreaterThanOrEqual(400);
    expect(p.min).toBe(300);
    expect(p.max).toBe(400);
  });

  it("reports the value at the reference time", () => {
    expect(buildPanel(ramp, 0, 10, 200, 100).current).toBe(400);
    expect(buildPanel(ramp, 0, 10, 200, 100, 5).current).toBe(350);
  });

  it("draws the line only between the first and last sample", () => {
    const h = SignalHistory.fromPairs([
      [4, 1],
      [6, 2],
    ]);
    const p = buildPanel(h, 0, 10, 100, 50);
    const xs = [...p.line.matchAll(/[ML]([\d.]+),/g)].map((m) => Number(m[1]));
    expect(Math.min(...xs)).toBeGreaterThanOrEqual(39);
    expect(Math.max(...xs)).toBeLessThanOrEqual(61);
  });

  it("holds the line flat across gaps (forward fill)", () => {
    const h = SignalHistory.fromPairs([
      [1, 10],
      [9, 20],
    ]);
    const p = buildPanel(h, 0, 10, 100, 50);
    const ys = [...p.line.matchAll(/,([\d.]+)/g)].map((m) => Number(m[1]));
    // Every point but the last sits at the first value's height.
    expect(new Set(ys.slice(0, -1)).size).toBe(1);
  });

  it("builds one band polygon per contiguous run", () => {
    const h = SignalHistory.fromPairs([
      [1, 10],
      [1.01, 12],
      [8, 20],
    ]);
    const p = buildPanel(h, 0, 10, 100, 50);
    expect(p.band.match(/Z/g)).toHaveLength(2);
  });
});

it("timeTicks and formatClock", () => {
  expect(timeTicks(0, 60)).toEqual([0, 15, 30, 45, 60]);
  expect(formatClock(75)).toBe("1:15");
  expect(formatClock(3725)).toBe("1:02:05");
  expect(formatClock(-30)).toBe("-0:30");
});

describe("HistoryRecorder", () => {
  const dbc = new Dbc(dbcJson as DbcJson);

  it("throttles live samples per signal", () => {
    const r = new HistoryRecorder(new Set([0x301]));
    const data = new Uint8Array(8);
    const decoded = dbc.decode(0x301, data)!;
    for (let i = 0; i < 100; i++) r.record(0x301, decoded, i * 0.01); // 1 s at 100 Hz
    const h = r.get("769:sys_voltage")!;
    expect(h.length).toBeLessThanOrEqual(Math.ceil(1 / LIVE_THROTTLE_S) + 1);
    expect(h.length).toBeGreaterThanOrEqual(3);
  });

  it("ignores frames outside its set and non-numeric signals", () => {
    const r = new HistoryRecorder(new Set([0x301]));
    r.record(0x202, dbc.decode(0x202, new Uint8Array(8)), 0);
    expect(r.series.size).toBe(0);
    r.record(0x301, null, 0);
    expect(r.series.size).toBe(0);
  });

  it("loads every chart sample from a trace on the trace clock", () => {
    const frames = parseTrc(
      readFileSync(join(__dirname, "../../trc/think-diag-20260820-220347.trc"), "utf8"),
    );
    const r = new HistoryRecorder(CHART_FRAME_IDS);
    r.loadTrace(frames, dbc);
    const v = r.get("769:sys_voltage")!;
    const n301 = frames.filter((f) => f.id === 0x301).length;
    expect(v.length).toBe(n301);
    expect(v.times[0]).toBeCloseTo(frames.find((f) => f.id === 0x301)!.timeMs / 1000);
    // Matches cantools on the same trace: pack current -7.3 to -7.0 A.
    const cur = r.get("769:sys_current")!.values;
    expect(Math.min(...cur)).toBeCloseTo(-7.3);
    expect(Math.max(...cur)).toBeCloseTo(-7.0);
  });
});
