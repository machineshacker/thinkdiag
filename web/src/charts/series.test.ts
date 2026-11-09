// Ported from tests/test_charting.py so both sides agree on the maths.
import { describe, expect, it } from "vitest";
import { binSeries, formatWindow, niceAxis, SignalHistory, tickDecimals } from "./series";

describe("SignalHistory", () => {
  it("appends and indexes", () => {
    const h = new SignalHistory();
    h.append(1, 10);
    h.append(2, 20);
    expect(h.length).toBe(2);
    expect([h.times, h.values]).toEqual([
      [1, 2],
      [10, 20],
    ]);
  });

  it("trims oldest past maxlen, in chunks", () => {
    const h = new SignalHistory(100);
    for (let i = 0; i < 1000; i++) h.append(i, i);
    expect(h.length).toBeGreaterThanOrEqual(100);
    expect(h.length).toBeLessThanOrEqual(125);
    expect(h.times.at(-1)).toBe(999);
    expect(h.times).toEqual([...h.times].sort((a, b) => a - b));
  });

  it("fromPairs sorts", () => {
    const h = SignalHistory.fromPairs([
      [3, 30],
      [1, 10],
      [2, 20],
    ]);
    expect(h.times).toEqual([1, 2, 3]);
    expect(h.values).toEqual([10, 20, 30]);
  });

  it("valueAt", () => {
    const h = SignalHistory.fromPairs([
      [1, 10],
      [2, 20],
      [3, 30],
    ]);
    expect(h.valueAt(0.5)).toBeNull();
    expect(h.valueAt(2)).toBe(20);
    expect(h.valueAt(2.9)).toBe(20);
    expect(h.valueAt(99)).toBe(30);
    expect(h.valueAt(2.5, 2.6)).toBeNull();
  });
});

describe("binSeries", () => {
  it("computes mean/min/max per column", () => {
    const bins = binSeries([0, 0.5, 1, 1.5, 3.5], [1, 3, 10, 20, 7], 0, 4, 4);
    expect(bins).toEqual([[2, 1, 3], [15, 10, 20], null, [7, 7, 7]]);
  });

  it("excludes samples outside the window", () => {
    expect(binSeries([-5, 1, 50], [100, 1, 100], 0, 2, 2)).toEqual([null, [1, 1, 1]]);
  });

  it("puts a sample at the window end in the last column", () => {
    expect(binSeries([2], [5], 0, 2, 2)).toEqual([null, [5, 5, 5]]);
  });

  it("handles empty input", () => {
    expect(binSeries([], [], 0, 1, 3)).toEqual([null, null, null]);
    expect(binSeries([1], [1], 0, 1, 0)).toEqual([]);
  });
});

describe("niceAxis", () => {
  it.each([
    [0, 100, [0, 100, 25]],
    [312.3, 348.9, [310, 350, 10]],
    [390.2, 390.4, [390.2, 390.4, 0.05]],
    [-22.1, 61.7, [-25, 75, 25]],
    [0, 1.6, [0, 2, 0.5]],
  ])("(%s, %s)", (vmin, vmax, want) => {
    const [lo, hi, step] = niceAxis(vmin, vmax);
    expect(lo).toBeCloseTo(want[0]);
    expect(hi).toBeCloseTo(want[1]);
    expect(step).toBeCloseTo(want[2]);
  });

  it.each([
    [0, 1],
    [-3.7, 2.2],
    [1234.5, 1299.9],
    [0.0012, 0.0019],
    [-100, -99],
    [17, 17],
    [0, 0],
  ])("covers (%s, %s) in four round steps", (vmin, vmax) => {
    const [lo, hi, step] = niceAxis(vmin, vmax);
    expect(lo).toBeLessThanOrEqual(vmin + 1e-9);
    expect(hi).toBeGreaterThanOrEqual(vmax - 1e-9);
    expect(hi - lo).toBeCloseTo(4 * step);
    const mantissa = step / 10 ** Math.floor(Math.log10(step));
    expect([1, 2, 2.5, 5, 10].some((m) => Math.abs(m - mantissa) < 1e-9)).toBe(true);
  });

  it("is order-insensitive", () => {
    expect(niceAxis(100, 0)).toEqual(niceAxis(0, 100));
  });
});

it("tickDecimals", () => {
  expect(tickDecimals(50)).toBe(0);
  expect(tickDecimals(2.5)).toBe(1);
  expect(tickDecimals(0.25)).toBe(2);
  expect(tickDecimals(0.05)).toBe(2);
});

it("formatWindow", () => {
  expect([30, 60, 300, 3600, 21600].map(formatWindow)).toEqual(["30s", "1m", "5m", "1h", "6h"]);
});
