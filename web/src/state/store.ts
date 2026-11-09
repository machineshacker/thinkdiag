/**
 * Latest-value store for decoded CAN traffic.  Live serial frames and trace
 * playback both feed it; the UI reads from it and redraws only what changed.
 */

import type { Dbc, Decoded, SignalValue } from "../can/dbc";
import { isSignalFaulted, isWarningActive } from "../can/faults";
import type { CanFrame } from "../can/trc";

export interface MessageState {
  id: number;
  data: Uint8Array;
  decoded: Decoded | null;
  count: number;
  /** Timestamp (ms, source clock) of the most recent frame. */
  lastMs: number;
  /** Smoothed interval between frames, ms; null until two frames seen. */
  periodMs: number | null;
}

export interface SignalAlert {
  id: number;
  message: string;
  signal: string;
  value: SignalValue;
}

export class SignalStore {
  readonly messages = new Map<number, MessageState>();
  /** IDs updated since the last takeDirty(); lets the UI patch rows in place. */
  private dirty = new Set<number>();
  private cleared = false;
  totalFrames = 0;

  constructor(readonly dbc: Dbc) {}

  ingest(frame: CanFrame, tMs: number): void {
    this.totalFrames += 1;
    const prev = this.messages.get(frame.id);
    const decoded = this.dbc.decode(frame.id, frame.data);
    if (prev) {
      const dt = tMs - prev.lastMs;
      prev.periodMs = prev.periodMs === null ? dt : prev.periodMs * 0.9 + dt * 0.1;
      prev.data = frame.data;
      prev.decoded = decoded;
      prev.count += 1;
      prev.lastMs = tMs;
    } else {
      this.messages.set(frame.id, {
        id: frame.id,
        data: frame.data,
        decoded,
        count: 1,
        lastMs: tMs,
        periodMs: null,
      });
    }
    this.dirty.add(frame.id);
  }

  /** Drop the latest frames for these IDs, so only fresh ones count again. */
  forget(ids: Iterable<number>): void {
    for (const id of ids) {
      if (this.messages.delete(id)) this.dirty.add(id);
    }
  }

  clear(): void {
    this.messages.clear();
    this.dirty.clear();
    this.totalFrames = 0;
    this.cleared = true;
  }

  /** IDs changed since the last call, and whether the store was cleared meanwhile. */
  takeDirty(): { ids: Set<number>; cleared: boolean } {
    const out = { ids: this.dirty, cleared: this.cleared };
    this.dirty = new Set();
    this.cleared = false;
    return out;
  }

  activeFaults(): SignalAlert[] {
    return this.alerts(this.dbc.faultSignals, isSignalFaulted);
  }

  activeWarnings(): SignalAlert[] {
    return this.alerts(this.dbc.warningSignals, isWarningActive);
  }

  /** Faults the BMS is holding until cleared (Latched_Flt_*). */
  latchedFaults(): SignalAlert[] {
    return this.alerts(this.dbc.latchedSignals, isSignalFaulted);
  }

  /** Past faults reported by history frames (e.g. BMS History_Flt_*). */
  historyFaults(): SignalAlert[] {
    return this.alerts(this.dbc.historySignals, isSignalFaulted);
  }

  private alerts(
    candidates: Map<number, string[]>,
    active: (v: SignalValue) => boolean,
  ): SignalAlert[] {
    const out: SignalAlert[] = [];
    for (const [id, names] of candidates) {
      const decoded = this.messages.get(id)?.decoded;
      if (!decoded) continue;
      for (const name of names) {
        const value = decoded.signals[name];
        if (value !== undefined && active(value)) {
          out.push({ id, message: decoded.name, signal: name, value });
        }
      }
    }
    return out.sort((a, b) => a.id - b.id || a.signal.localeCompare(b.signal));
  }
}
