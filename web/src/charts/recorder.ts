/**
 * Per-signal history for charts, keyed "frameId:signal".
 *
 * Live: samples are throttled to one per signal per THROTTLE_S (like the
 * TUI's _record_history) and capped at the longest chart window.
 * Trace: the whole trace is loaded up front with no throttle or cap
 * (_populate_history_from_trc), so any window can be viewed.
 */

import type { Dbc, Decoded } from "../can/dbc";
import type { TrcMessage } from "../can/trc";
import { signalKey } from "../dashboard/config";
import { SignalHistory } from "./series";

export const LIVE_THROTTLE_S = 0.25;
/** 6 h (the longest window) at one sample per LIVE_THROTTLE_S. */
export const LIVE_MAXLEN = (6 * 3600) / LIVE_THROTTLE_S;

export class HistoryRecorder {
  readonly series = new Map<string, SignalHistory>();

  constructor(private readonly frameIds: Set<number>) {}

  get(key: string): SignalHistory | undefined {
    return this.series.get(key);
  }

  clear(): void {
    this.series.clear();
  }

  /** Record one live frame's numeric signals at time `tS` (seconds). */
  record(frameId: number, decoded: Decoded | null, tS: number): void {
    if (!decoded || !this.frameIds.has(frameId)) return;
    for (const [name, v] of Object.entries(decoded.signals)) {
      if (typeof v !== "number") continue;
      const key = signalKey(frameId, name);
      let h = this.series.get(key);
      if (!h) {
        h = new SignalHistory(LIVE_MAXLEN);
        this.series.set(key, h);
      }
      const last = h.times.length ? h.times[h.times.length - 1] : -Infinity;
      if (last < tS - LIVE_THROTTLE_S) h.append(tS, v);
    }
  }

  /** Replace history with every sample from a trace (trace clock, seconds). */
  loadTrace(frames: TrcMessage[], dbc: Dbc): void {
    this.series.clear();
    for (const f of frames) {
      if (!this.frameIds.has(f.id)) continue;
      const decoded = dbc.decode(f.id, f.data);
      if (!decoded) continue;
      const t = f.timeMs / 1000;
      for (const [name, v] of Object.entries(decoded.signals)) {
        if (typeof v !== "number") continue;
        const key = signalKey(f.id, name);
        let h = this.series.get(key);
        if (!h) {
          h = new SignalHistory();
          this.series.set(key, h);
        }
        h.append(t, v);
      }
    }
    for (const h of this.series.values()) h.ensureSorted();
  }
}
