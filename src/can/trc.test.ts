import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { parseTrc, parseTrcLine, TrcRecorder } from "./trc";

const TRC_DIR = join(__dirname, "../../trc");

describe("parseTrcLine", () => {
  it("parses a data line", () => {
    expect(parseTrcLine("     1)       5.0  Rx   0202  8  00 00 00 00 00 00 00 00")).toEqual({
      msgNum: 1,
      timeMs: 5,
      direction: "Rx",
      id: 0x202,
      dlc: 8,
      data: new Uint8Array(8),
    });
  });

  it("parses hex data and Tx", () => {
    const m = parseTrcLine("   10)     100.5  Tx   0301  8  FF A0 12 34 56 78 9A BC")!;
    expect(m.direction).toBe("Tx");
    expect(m.id).toBe(0x301);
    expect(Array.from(m.data)).toEqual([0xff, 0xa0, 0x12, 0x34, 0x56, 0x78, 0x9a, 0xbc]);
  });

  it("skips comments, headers and blanks", () => {
    for (const line of ["", "   ", ";  comment", ";$FILEVERSION=1.1", "garbage"]) {
      expect(parseTrcLine(line)).toBeNull();
    }
  });
});

describe("parseTrc", () => {
  it("parses a real trace with CRLF or LF endings", () => {
    const text = readFileSync(join(TRC_DIR, "think-diag-20261202-140652-CDCM-reset-noHV.trc"), "utf8");
    const frames = parseTrc(text);
    expect(frames.length).toBeGreaterThan(300);
    expect(parseTrc(text.replace(/\r?\n/g, "\r\n"))).toEqual(frames);
    // Monotonic timestamps
    for (let i = 1; i < frames.length; i++) {
      expect(frames[i].timeMs).toBeGreaterThanOrEqual(frames[i - 1].timeMs);
    }
  });
});

describe("TrcRecorder", () => {
  it("writes a file parseTrc reads back", () => {
    let t = 1000;
    const rec = new TrcRecorder(new Date(2026, 10, 2, 9, 5, 7), () => t);
    rec.write({ id: 0x202, data: Uint8Array.from([1, 2, 3]) });
    t += 12.34;
    rec.write({ id: 0x61e, data: Uint8Array.from([4, 0x11, 0, 0, 0, 0, 0, 0]) }, "Tx");

    expect(rec.msgCount).toBe(2);
    const out = rec.toString();
    expect(out.startsWith(";$FILEVERSION=1.1\n;$STARTTIME=")).toBe(true);
    expect(out).toContain(";   Start time: 11/2/2026 09:05:07.000.0");

    const back = parseTrc(out);
    expect(back.map((m) => [m.msgNum, m.timeMs, m.direction, m.id, Array.from(m.data)])).toEqual([
      [1, 0, "Rx", 0x202, [1, 2, 3]],
      [2, 12.3, "Tx", 0x61e, [4, 0x11, 0, 0, 0, 0, 0, 0]],
    ]);
  });

  it("matches TrcWriter's line layout", () => {
    const rec = new TrcRecorder(new Date(), () => 0);
    rec.write({ id: 0x202, data: Uint8Array.from([0xab]) });
    expect(rec.toString().split("\n").at(-2)).toBe(
      "     1)         0.0  Rx       202  1  AB ",
    );
  });

  it("names files like the TUI", () => {
    expect(new TrcRecorder(new Date(2026, 0, 3, 4, 5, 6)).filename()).toBe(
      "think-diag-20260103-040506.trc",
    );
  });
});
