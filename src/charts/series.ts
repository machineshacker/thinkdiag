/**
 * Time-series helpers, ported from think_diag.charting: SignalHistory,
 * bin_series, nice_axis, tick_decimals.  Times are seconds.
 */

export type Bin = [mean: number, lo: number, hi: number];

/** Time-ordered samples in parallel arrays so windows are found by bisection. */
export class SignalHistory {
  times: number[] = [];
  values: number[] = [];

  constructor(readonly maxlen: number | null = null) {}

  static fromPairs(pairs: Iterable<[number, number]>): SignalHistory {
    const h = new SignalHistory();
    for (const [t, v] of pairs) {
      h.times.push(t);
      h.values.push(v);
    }
    h.ensureSorted();
    return h;
  }

  get length(): number {
    return this.times.length;
  }

  append(t: number, v: number): void {
    this.times.push(t);
    this.values.push(v);
    // Trim in chunks so appends stay amortised O(1).
    if (this.maxlen !== null && this.times.length > this.maxlen + (this.maxlen >> 2)) {
      const drop = this.times.length - this.maxlen;
      this.times.splice(0, drop);
      this.values.splice(0, drop);
    }
  }

  ensureSorted(): void {
    const ts = this.times;
    for (let i = 1; i < ts.length; i++) {
      if (ts[i - 1] > ts[i]) {
        const idx = ts.map((_, j) => j).sort((a, b) => ts[a] - ts[b] || a - b);
        this.times = idx.map((j) => ts[j]);
        this.values = idx.map((j) => this.values[j]);
        return;
      }
    }
  }

  /** Last value at or before `t`; null if none, or if older than `notBefore`. */
  valueAt(t: number, notBefore?: number): number | null {
    const i = bisectRight(this.times, t) - 1;
    if (i < 0) return null;
    if (notBefore !== undefined && this.times[i] < notBefore) return null;
    return this.values[i];
  }
}

export function bisectLeft(a: number[], x: number): number {
  let lo = 0;
  let hi = a.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (a[mid] < x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export function bisectRight(a: number[], x: number): number {
  let lo = 0;
  let hi = a.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (a[mid] <= x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/**
 * Split [tStart, tEnd] into `n` equal columns; (mean, min, max) per column
 * or null for an empty one.  A sample exactly at tEnd lands in the last column.
 */
export function binSeries(
  times: number[],
  values: number[],
  tStart: number,
  tEnd: number,
  n: number,
): (Bin | null)[] {
  if (n <= 0 || tEnd <= tStart) return [];
  const span = tEnd - tStart;
  const idx: number[] = [];
  for (let i = 0; i < n; i++) idx.push(bisectLeft(times, tStart + (span * i) / n));
  idx.push(bisectRight(times, tEnd));
  const out: (Bin | null)[] = [];
  for (let c = 0; c < n; c++) {
    const a = idx[c];
    const b = idx[c + 1];
    if (a >= b) {
      out.push(null);
      continue;
    }
    let sum = 0;
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = a; i < b; i++) {
      const v = values[i];
      sum += v;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    out.push([sum / (b - a), lo, hi]);
  }
  return out;
}

const NICE_MULTIPLIERS = [1, 2, 2.5, 5];

/**
 * Round-number axis [lo, hi, step] covering [vmin, vmax] in exactly
 * `intervals` steps of 1, 2, 2.5 or 5 × 10^k.
 */
export function niceAxis(vmin: number, vmax: number, intervals = 4): [number, number, number] {
  if (vmin > vmax) [vmin, vmax] = [vmax, vmin];
  let span = vmax - vmin;
  if (span <= 0) {
    const pad = Math.abs(vmax) * 0.05 || 0.5;
    vmin -= pad;
    vmax += pad;
    span = vmax - vmin;
  }
  const raw = span / intervals;
  let exp = Math.floor(Math.log10(raw));
  for (;;) {
    for (const m of NICE_MULTIPLIERS) {
      const step = m * 10 ** exp;
      if (step < raw * (1 - 1e-9)) continue;
      const lo = Math.floor(vmin / step + 1e-9) * step;
      const hi = lo + intervals * step;
      if (hi >= vmax - step * 1e-9) return [clean(lo), clean(hi), step];
    }
    exp += 1;
  }
}

function clean(x: number): number {
  const r = Math.round(x * 1e10) / 1e10;
  return r === 0 ? 0 : r;
}

/** Decimals needed to show multiples of `step` exactly (2.5 → 1, 50 → 0). */
export function tickDecimals(step: number): number {
  for (let d = 0; d < 7; d++) {
    const scaled = step * 10 ** d;
    if (Math.abs(scaled - Math.round(scaled)) < 1e-6 * Math.max(1, scaled)) return d;
  }
  return 6;
}

/** Window label like the TUI's _format_window: 30s, 5m, 3h. */
export function formatWindow(s: number): string {
  if (s < 60) return `${Math.floor(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  return `${Math.floor(s / 3600)}h`;
}
