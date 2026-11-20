/**
 * Trace playback: replays parsed .trc frames into a SignalStore against a
 * virtual clock.  The caller drives it with tick(realElapsedMs), typically
 * from requestAnimationFrame, which keeps it deterministic under test.
 */

import type { TrcMessage } from "../can/trc";
import type { SignalStore } from "./store";

export class TracePlayer {
  /** Current playback position on the trace's own clock (ms). */
  positionMs = 0;
  playing = false;
  speed = 1;
  /** Index of the next frame to apply. */
  private next = 0;

  constructor(
    readonly name: string,
    readonly frames: TrcMessage[],
    private readonly store: SignalStore,
  ) {
    this.seek(0);
  }

  get startMs(): number {
    return this.frames.length ? this.frames[0].timeMs : 0;
  }

  get endMs(): number {
    return this.frames.length ? this.frames[this.frames.length - 1].timeMs : 0;
  }

  get atEnd(): boolean {
    return this.next >= this.frames.length;
  }

  /**
   * Jump to `ms`.  The store is rebuilt from the latest frame of each ID at
   * or before that point, so a seek costs one decode per ID rather than one
   * per frame.
   */
  seek(ms: number): void {
    const t = Math.min(Math.max(ms, this.startMs), this.endMs);
    this.store.clear();
    const end = this.indexAfter(t);
    const latest = new Map<number, number>();
    for (let i = 0; i < end; i++) latest.set(this.frames[i].id, i);
    for (const i of [...latest.values()].sort((a, b) => a - b)) {
      const f = this.frames[i];
      this.store.ingest(f, f.timeMs);
    }
    this.next = end;
    this.positionMs = t;
  }

  /**
   * Advance by `realMs` of wall time scaled by speed, applying frames in
   * order.  Returns the frames applied, for the raw log.
   */
  tick(realMs: number): TrcMessage[] {
    if (!this.playing) return [];
    const target = Math.min(this.positionMs + realMs * this.speed, this.endMs);
    const from = this.next;
    while (this.next < this.frames.length && this.frames[this.next].timeMs <= target) {
      const f = this.frames[this.next++];
      this.store.ingest(f, f.timeMs);
    }
    this.positionMs = target;
    if (this.atEnd) this.playing = false;
    return this.frames.slice(from, this.next);
  }

  play(): void {
    if (this.atEnd) this.seek(this.startMs);
    this.playing = true;
  }

  pause(): void {
    this.playing = false;
  }

  /** First frame index with timeMs > t (binary search). */
  private indexAfter(t: number): number {
    let lo = 0;
    let hi = this.frames.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.frames[mid].timeMs <= t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
}
