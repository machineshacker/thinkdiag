import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import { parseTrc } from "../can/trc";
import dbcJson from "../generated/thinkcan.json";
import { TracePlayer } from "./player";
import { SignalStore } from "./store";

const dbc = new Dbc(dbcJson as DbcJson);
const frames = parseTrc(
  readFileSync(join(__dirname, "../../trc/think-diag-20261202-140652-CDCM-reset-noHV.trc"), "utf8"),
);

describe("SignalStore", () => {
  it("tracks latest value, count and period per ID", () => {
    const s = new SignalStore(dbc);
    s.ingest({ id: 0x202, data: new Uint8Array(8) }, 0);
    s.ingest({ id: 0x202, data: new Uint8Array(8) }, 10);
    const m = s.messages.get(0x202)!;
    expect(m.count).toBe(2);
    expect(m.periodMs).toBe(10);
    expect(m.decoded?.name).toBeTruthy();
    expect(s.totalFrames).toBe(2);
  });

  it("keeps unknown IDs with null decode", () => {
    const s = new SignalStore(dbc);
    s.ingest({ id: 0x7fe, data: Uint8Array.from([1]) }, 0);
    expect(s.messages.get(0x7fe)?.decoded).toBeNull();
  });

  it("reports dirty IDs once and flags clears", () => {
    const s = new SignalStore(dbc);
    s.ingest({ id: 0x202, data: new Uint8Array(8) }, 0);
    expect([...s.takeDirty().ids]).toEqual([0x202]);
    expect(s.takeDirty().ids.size).toBe(0);
    s.clear();
    expect(s.takeDirty().cleared).toBe(true);
    expect(s.takeDirty().cleared).toBe(false);
  });

  it("raises a fault when a fault signal is non-zero", () => {
    const [id, names] = [...dbc.faultSignals].find(([fid]) => {
      const msg = dbc.message(fid)!;
      return msg.signals.some((sig) => !sig.choices && sig.length === 1);
    })!;
    const msg = dbc.message(id)!;
    const s = new SignalStore(dbc);
    s.ingest({ id, data: new Uint8Array(msg.length) }, 0);
    const clean = s.activeFaults().filter((a) => a.id === id && names.includes(a.signal));
    s.ingest({ id, data: new Uint8Array(msg.length).fill(0xff) }, 1);
    const faulted = s.activeFaults().filter((a) => a.id === id);
    expect(faulted.length).toBeGreaterThan(clean.length);
  });
});

describe("fault history", () => {
  it("lists history faults separately from live faults", () => {
    const s = new SignalStore(dbc);
    for (const f of frames) s.ingest(f, f.timeMs); // the PTC-latched car has history bits set
    const history = s.historyFaults();
    expect(history.length).toBeGreaterThan(0);
    expect(history.every((a) => [0x443, 0x444, 0x723].includes(a.id))).toBe(true);
    const live = [...s.activeFaults(), ...s.activeWarnings()];
    expect(live.some((a) => [0x443, 0x444, 0x723].includes(a.id))).toBe(false);
  });
});

describe("latched faults", () => {
  it("lists 0x722 apart from live faults and history", () => {
    const s = new SignalStore(dbc);
    s.ingest({ id: 0x722, data: new Uint8Array(8).fill(0xff) }, 0);
    const latched = s.latchedFaults();
    expect(latched.length).toBeGreaterThan(0);
    expect(latched.every((a) => a.id === 0x722)).toBe(true);
    expect(s.activeFaults()).toEqual([]);
    expect(s.historyFaults()).toEqual([]);
  });
});

describe("VCU stored errors", () => {
  it("go to history, not faults or warnings", () => {
    const s = new SignalStore(dbc);
    s.ingest({ id: 0x444, data: new Uint8Array(8).fill(0xff) }, 0);
    s.ingest({ id: 0x443, data: new Uint8Array(8).fill(0xff) }, 0);
    expect(s.activeFaults()).toEqual([]);
    expect(s.activeWarnings()).toEqual([]);
    const ids = new Set(s.historyFaults().map((a) => a.id));
    expect(ids).toEqual(new Set([0x443, 0x444]));
  });
});

describe("TracePlayer", () => {
  it("starts at the first frame with its IDs applied", () => {
    const s = new SignalStore(dbc);
    const p = new TracePlayer("t", frames, s);
    expect(p.positionMs).toBe(frames[0].timeMs);
    expect(s.messages.size).toBeGreaterThan(0);
  });

  it("plays frames in order up to the virtual clock, scaled by speed", () => {
    const s = new SignalStore(dbc);
    const p = new TracePlayer("t", frames, s);
    p.speed = 2;
    p.play();
    const played = p.tick(50);
    expect(p.positionMs).toBe(frames[0].timeMs + 100);
    expect(played.every((f) => f.timeMs > frames[0].timeMs && f.timeMs <= p.positionMs)).toBe(true);
  });

  it("does nothing while paused", () => {
    const p = new TracePlayer("t", frames, new SignalStore(dbc));
    expect(p.tick(1000)).toEqual([]);
    expect(p.positionMs).toBe(frames[0].timeMs);
  });

  it("seek rebuilds the store to match a straight playthrough", () => {
    const target = frames[Math.floor(frames.length / 2)].timeMs;

    const played = new SignalStore(dbc);
    const a = new TracePlayer("a", frames, played);
    a.play();
    a.tick(target - a.startMs);

    const sought = new SignalStore(dbc);
    new TracePlayer("b", frames, sought).seek(target);

    const latest = (s: SignalStore) =>
      [...s.messages.values()].map((m) => [m.id, Array.from(m.data)]).sort((x, y) => +x[0] - +y[0]);
    expect(latest(sought)).toEqual(latest(played));
  });

  it("stops at the end and restarts on play", () => {
    const p = new TracePlayer("t", frames, new SignalStore(dbc));
    p.play();
    p.tick(1e9);
    expect(p.atEnd).toBe(true);
    expect(p.playing).toBe(false);
    p.play();
    expect(p.positionMs).toBe(p.startMs);
    expect(p.playing).toBe(true);
  });
});
