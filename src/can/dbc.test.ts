import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import dbcJson from "../generated/thinkcan.json";
import { Dbc, extractRaw, type DbcJson, type DbcSignal } from "./dbc";

const dbc = new Dbc(dbcJson as DbcJson);
const GOLDEN_DIR = join(__dirname, "../../test/golden");

interface GoldenFrame {
  id: number;
  data: string;
  decoded: { name: string; signals: Record<string, number | string> } | null;
}

const fromHex = (hex: string) =>
  Uint8Array.from(hex.match(/../g) ?? [], (b) => parseInt(b, 16));

describe("parity with cantools (tools/export_golden.py)", () => {
  // Decode fixtures only; bms_codes.json is the constants fixture (bmsCodes.test.ts).
  const files = readdirSync(GOLDEN_DIR).filter((f) => f.endsWith(".json") && f !== "bms_codes.json");

  it("has golden fixtures", () => expect(files.length).toBeGreaterThan(0));

  for (const file of files) {
    const golden = JSON.parse(readFileSync(join(GOLDEN_DIR, file), "utf8")) as {
      trace: string;
      frames: GoldenFrame[];
    };
    it(`decodes every frame of ${golden.trace} identically`, () => {
      let compared = 0;
      for (const f of golden.frames) {
        const got = dbc.decode(f.id, fromHex(f.data));
        expect(got, `0x${f.id.toString(16)} ${f.data}`).toEqual(f.decoded);
        if (f.decoded) compared++;
      }
      expect(compared).toBeGreaterThan(0);
    });
  }
});

describe("Dbc", () => {
  it("returns null for unknown IDs", () => {
    expect(dbc.decode(0x7ff, new Uint8Array(8))).toBeNull();
  });

  it("returns null when data is shorter than the message (cantools DecodeError)", () => {
    const msg = dbc.message(0x301)!;
    expect(dbc.decode(0x301, new Uint8Array(msg.length - 1))).toBeNull();
  });

  it("ignores excess bytes like cantools allow_excess", () => {
    const msg = dbc.message(0x301)!;
    const exact = new Uint8Array(msg.length).fill(0x12);
    const long = new Uint8Array(msg.length + 2).fill(0x12);
    expect(dbc.decode(0x301, long)).toEqual(dbc.decode(0x301, exact));
  });

  it("exposes the exported fault and warning maps", () => {
    expect(dbc.faultSignals.size).toBeGreaterThan(0);
    expect(dbc.warningSignals.size).toBeGreaterThan(0);
  });
});

describe("extractRaw", () => {
  const sig = (over: Partial<DbcSignal>): DbcSignal => ({
    name: "s",
    start: 7,
    length: 8,
    bigEndian: true,
    signed: false,
    scale: 1,
    offset: 0,
    min: null,
    max: null,
    unit: "",
    choices: null,
    ...over,
  });

  it("reads a big-endian field spanning bytes", () => {
    // start=7 (MSB of byte 0), 16 bits → bytes 0..1 as a big-endian word
    expect(extractRaw(sig({ length: 16 }), Uint8Array.from([0x12, 0x34]))).toBe(0x1234);
  });

  it("reads a little-endian field", () => {
    expect(
      extractRaw(sig({ start: 0, length: 16, bigEndian: false }), Uint8Array.from([0x34, 0x12])),
    ).toBe(0x1234);
  });

  it("sign-extends signed fields", () => {
    expect(extractRaw(sig({ signed: true }), Uint8Array.from([0xff]))).toBe(-1);
    expect(extractRaw(sig({ signed: true }), Uint8Array.from([0x80]))).toBe(-128);
  });

  it("keeps 64-bit values exact via BigInt", () => {
    const data = Uint8Array.from([0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xfe]);
    expect(extractRaw(sig({ length: 64 }), data)).toBe(0xfffffffffffffffen);
    expect(extractRaw(sig({ length: 64, signed: true }), data)).toBe(-2);
  });
});

describe("ignored alert signals", () => {
  it("drops front demist and rectifier ID fields from faults and warnings", () => {
    const all = [...dbc.faultSignals, ...dbc.warningSignals].flatMap(([id, ns]) =>
      ns.map((n) => `${id.toString(16)}:${n}`),
    );
    expect(all.filter((k) => /FrontDemist|RectifierID/.test(k))).toEqual([]);
  });

  it("keeps the rest of those messages, including rear demist", () => {
    expect(dbc.faultSignals.get(0x409)).toContain("RearDemistOC");
    expect(dbc.faultSignals.get(0x355)!.length).toBeGreaterThan(0);
  });

  it("still decodes the ignored signals for the table", () => {
    expect(dbc.decode(0x409, new Uint8Array(8))!.signals).toHaveProperty("FrontDemist1OC");
  });

  it("names only signals that exist in the DBC", async () => {
    const { IGNORED_ALERT_SIGNALS } = await import("./ignored");
    for (const i of IGNORED_ALERT_SIGNALS) {
      const names = dbc.message(i.frameId)!.signals.map((s) => s.name);
      const hit = names.some((n) => (typeof i.signal === "string" ? n === i.signal : i.signal.test(n)));
      expect(hit, `${i.frameId.toString(16)} ${i.signal}`).toBe(true);
    }
  });
});

describe("history fault frames", () => {
  it.each([
    [0x443, "VCUStored"],
    [0x444, "VCUStored"],
    [0x723, "History_Flt_"],
  ])("moves 0x%s out of live faults and warnings into history", (id, prefix) => {
    expect(dbc.faultSignals.has(id)).toBe(false);
    expect(dbc.warningSignals.has(id)).toBe(false);
    const hist = dbc.historySignals.get(id)!;
    expect(hist.length).toBeGreaterThan(30);
    expect(hist.every((n) => n.startsWith(prefix))).toBe(true);
  });

  it("leaves only the active BMS fault frame live", () => {
    expect(dbc.faultSignals.has(0x721)).toBe(true);
    expect([...dbc.historySignals.keys()].sort()).toEqual([0x443, 0x444, 0x723]);
  });

  it("moves 0x722 latched faults into their own category", () => {
    expect(dbc.faultSignals.has(0x722)).toBe(false);
    expect(dbc.warningSignals.has(0x722)).toBe(false);
    expect(dbc.historySignals.has(0x722)).toBe(false);
    expect([...dbc.latchedSignals.keys()]).toEqual([0x722]);
    const sigs = dbc.latchedSignals.get(0x722)!;
    expect(sigs).toHaveLength(46);
    expect(sigs.every((n) => n.startsWith("Latched_Flt_"))).toBe(true);
  });

  it("labels history signals without their redundant prefix/suffix", async () => {
    const { storedLabel: historyLabel } = await import("./stored");
    expect(historyLabel(0x443, "VCUStoredMILLightSC")).toBe("MILLight");
    expect(historyLabel(0x444, "VCUStoredMILLightOC")).toBe("MILLight");
    expect(historyLabel(0x723, "History_Flt_Cont1_Stuck_Open")).toBe("Cont1_Stuck_Open");
    expect(historyLabel(0x722, "Latched_Flt_Cont1_Stuck_Open")).toBe("Cont1_Stuck_Open");
    expect(historyLabel(0x301, "sys_voltage")).toBe("sys_voltage");
    // Every real history signal keeps a non-empty, distinct label within its frame.
    for (const [id, names] of [...dbc.historySignals, ...dbc.latchedSignals]) {
      const labels = names.map((n) => historyLabel(id, n));
      expect(labels.every((l) => l.length > 0)).toBe(true);
      expect(new Set(labels).size).toBe(labels.length);
    }
  });
});
