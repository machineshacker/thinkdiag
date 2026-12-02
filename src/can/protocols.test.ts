import { describe, expect, it } from "vitest";
import {
  baudProbeOrder,
  BinaryCodec,
  countBinaryFrames,
  detectProtocol,
  parseSlcanLine,
  SlcanCodec,
} from "./protocols";

const bytes = (...b: number[]) => Uint8Array.from(b);
const ascii = (s: string) => new TextEncoder().encode(s);
const text = (b: Uint8Array) => new TextDecoder().decode(b);

describe("BinaryCodec", () => {
  const frame = bytes(0xaa, 0xc2, 0x02, 0x02, 0x11, 0x22, 0x55); // id 0x202, 2 bytes

  it("decodes a frame", () => {
    expect(new BinaryCodec().feed(frame)).toEqual([{ id: 0x202, data: bytes(0x11, 0x22) }]);
  });

  it("reassembles a frame split across chunks", () => {
    const c = new BinaryCodec();
    expect(c.feed(frame.slice(0, 3))).toEqual([]);
    expect(c.feed(frame.slice(3))).toEqual([{ id: 0x202, data: bytes(0x11, 0x22) }]);
  });

  it("skips leading garbage and resyncs past a false start byte", () => {
    // 0x13 junk, then an AA whose end byte is wrong, then a real frame
    const junk = bytes(0x13, 0xaa, 0xc1, 0x00, 0x00, 0x00, 0x00);
    expect(new BinaryCodec().feed(Uint8Array.from([...junk, ...frame]))).toEqual([
      { id: 0x202, data: bytes(0x11, 0x22) },
    ]);
  });

  it("decodes back-to-back frames including DLC 0", () => {
    const empty = bytes(0xaa, 0xc0, 0x1e, 0x06, 0x55);
    expect(new BinaryCodec().feed(Uint8Array.from([...empty, ...frame]))).toEqual([
      { id: 0x61e, data: bytes() },
      { id: 0x202, data: bytes(0x11, 0x22) },
    ]);
  });

  it("encodes like BinarySerialBus.send", () => {
    const data = bytes(0x04, 0x11, 0, 0, 0, 0, 0, 0);
    expect(new BinaryCodec().encode({ id: 0x61e, data })).toEqual(
      Uint8Array.from([0xaa, 0xc8, 0x1e, 0x06, ...data, 0x55]),
    );
  });

  it("round-trips", () => {
    const c = new BinaryCodec();
    const f = { id: 0x7ff, data: bytes(1, 2, 3, 4, 5, 6, 7, 8) };
    expect(c.feed(c.encode(f))).toEqual([f]);
  });
});

describe("SlcanCodec", () => {
  it("sends close, bitrate, open on init", () => {
    expect(new SlcanCodec(500_000).init().map(text)).toEqual(["C\r", "S6\r", "O\r"]);
  });

  it("rejects bitrates SLCAN can't express", () => {
    expect(() => new SlcanCodec(333_333)).toThrow();
  });

  it("decodes standard and extended frames across chunks", () => {
    const c = new SlcanCodec();
    expect(c.feed(ascii("t2028000000"))).toEqual([]);
    expect(c.feed(ascii("0000000000\rT1234567821122\r"))).toEqual([
      { id: 0x202, data: new Uint8Array(8) },
      { id: 0x12345678, data: bytes(0x11, 0x22) },
    ]);
  });

  it("ignores acks, error bells, and remote frames", () => {
    expect(new SlcanCodec().feed(ascii("\r\x07z\rr2020\rt3011AB\r"))).toEqual([
      { id: 0x301, data: bytes(0xab) },
    ]);
  });

  it("tolerates a trailing timestamp", () => {
    expect(parseSlcanLine("t30111A2B3C")).toEqual({ id: 0x301, data: bytes(0x1a) });
  });

  it("rejects truncated data", () => {
    expect(parseSlcanLine("t3012AB")).toBeNull();
  });

  it("encodes and round-trips", () => {
    const c = new SlcanCodec();
    const f = { id: 0x61e, data: bytes(0x04, 0x11, 0, 0, 0, 0, 0, 0) };
    expect(text(c.encode(f))).toBe("t61E80411000000000000\r");
    expect(c.feed(c.encode(f))).toEqual([f]);
  });
});

describe("detectProtocol", () => {
  it("detects binary streams", () => {
    const f = [0xaa, 0xc2, 0x02, 0x02, 0x11, 0x22, 0x55];
    expect(detectProtocol(Uint8Array.from([...f, ...f, ...f]))).toBe("binary");
  });

  it("defaults to slcan for silence or ASCII", () => {
    expect(detectProtocol(bytes())).toBe("slcan");
    expect(detectProtocol(ascii("t2028000000000000000\r"))).toBe("slcan");
  });
});

describe("countBinaryFrames", () => {
  it("ignores stray 0xAA/0x55 bytes from a wrong serial rate", () => {
    const noise = Uint8Array.from(Array.from({ length: 100 }, (_, i) => [0xaa, 0x12, 0x55][i % 3]));
    expect(countBinaryFrames(noise)).toBe(0);
    expect(detectProtocol(noise)).toBe("slcan");
  });

  it("counts frames and puts the requested rate first", () => {
    const f = [0xaa, 0xc2, 0x02, 0x02, 0x11, 0x22, 0x55];
    expect(countBinaryFrames(Uint8Array.from([...f, ...f, ...f]))).toBe(3);
    expect(baudProbeOrder(2_000_000)).toEqual([2_000_000, 4_000_000, 1_000_000, 115_200]);
    expect(baudProbeOrder(115_200)[0]).toBe(115_200);
  });
});
