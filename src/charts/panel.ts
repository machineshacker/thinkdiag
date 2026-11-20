/**
 * Geometry for one chart panel: a single signal over a time window, drawn
 * as a per-column mean line over a min..max band so short spikes stay
 * visible at long windows (as the TUI chart does).  Pure: returns SVG path
 * strings and tick positions; the view only places them.
 */

import { binSeries, niceAxis, tickDecimals, type Bin, type SignalHistory } from "./series";

/** Pixels per bin column. */
const COL_PX = 2;

export interface Tick {
  value: number;
  label: string;
  y: number;
}

export interface PanelModel {
  /** No samples inside the window. */
  empty: boolean;
  lo: number;
  hi: number;
  ticks: Tick[];
  /** SVG path for the mean line. */
  line: string;
  /** SVG path for the min..max band (closed polygons per contiguous run). */
  band: string;
  /** Value at the reference time (end of window, or the trace cursor). */
  current: number | null;
  /** Window min/max of the raw samples. */
  min: number | null;
  max: number | null;
}

/**
 * Port of _trace_chart_range: the whole trace when it fits the window,
 * otherwise a window centred on the cursor and clamped to the trace.
 */
export function traceChartRange(
  windowS: number,
  startS: number,
  endS: number,
  cursorS: number,
): [number, number] {
  if (windowS >= endS - startS) return [startS, startS + windowS];
  const t0 = Math.max(startS, Math.min(endS - windowS, cursorS - windowS / 2));
  return [t0, t0 + windowS];
}

export function buildPanel(
  hist: SignalHistory | undefined,
  t0: number,
  t1: number,
  width: number,
  height: number,
  refT: number = t1,
): PanelModel {
  const n = Math.max(1, Math.floor(width / COL_PX));
  const bins = hist ? binSeries(hist.times, hist.values, t0, t1, n) : [];
  const present = bins.filter((b): b is Bin => b !== null);
  if (!present.length) {
    return { empty: true, lo: 0, hi: 1, ticks: [], line: "", band: "", current: null, min: null, max: null };
  }

  const min = Math.min(...present.map((b) => b[1]));
  const max = Math.max(...present.map((b) => b[2]));
  const [lo, hi, step] = niceAxis(min, max);
  const dec = tickDecimals(step);
  const y = (v: number) => round2(((hi - v) / (hi - lo)) * height);
  const x = (col: number) => round2(((col + 0.5) * width) / n);

  const ticks: Tick[] = [];
  for (let i = 0; i <= 4; i++) {
    const value = lo + step * i;
    ticks.push({ value, label: value.toFixed(dec), y: y(value) });
  }

  // Mean line, held flat across empty columns between samples (the TUI's
  // forward fill) but not extended before the first or after the last.
  const first = bins.findIndex((b) => b !== null);
  let last = bins.length - 1;
  while (bins[last] === null) last--;
  const pts: string[] = [];
  let held = bins[first]![0];
  for (let c = first; c <= last; c++) {
    const b = bins[c];
    if (b) held = b[0];
    pts.push(`${x(c)},${y(held)}`);
  }
  const line = pts.length === 1 ? `M${pts[0]}h0.01` : `M${pts.join("L")}`;

  // Band: one closed polygon per run of non-empty columns, widened by half
  // a column each side so single-column spikes still have area.
  const runs: string[] = [];
  let c = 0;
  while (c < bins.length) {
    if (!bins[c]) {
      c++;
      continue;
    }
    const start = c;
    while (c < bins.length && bins[c]) c++;
    const top: string[] = [];
    const bottom: string[] = [];
    for (let k = start; k < c; k++) {
      const [, blo, bhi] = bins[k]!;
      const xl = round2((k * width) / n);
      const xr = round2(((k + 1) * width) / n);
      top.push(`${xl},${y(bhi)}`, `${xr},${y(bhi)}`);
      bottom.unshift(`${xr},${y(blo)}`, `${xl},${y(blo)}`);
    }
    runs.push(`M${top.join("L")}L${bottom.join("L")}Z`);
  }

  return {
    empty: false,
    lo,
    hi,
    ticks,
    line,
    band: runs.join(""),
    current: hist!.valueAt(Math.min(refT, t1), t0),
    min,
    max,
  };
}

/** Evenly spaced time ticks for the shared x axis. */
export function timeTicks(t0: number, t1: number, count = 5): number[] {
  return Array.from({ length: count }, (_, i) => t0 + ((t1 - t0) * i) / (count - 1));
}

/** Format seconds as m:ss or h:mm:ss (trace clock). */
export function formatClock(s: number): string {
  const sign = s < 0 ? "-" : "";
  const a = Math.abs(s);
  const h = Math.floor(a / 3600);
  const m = Math.floor((a % 3600) / 60);
  const sec = Math.floor(a % 60);
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${sign}${h}:${pad(m)}:${pad(sec)}` : `${sign}${m}:${pad(sec)}`;
}

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}
