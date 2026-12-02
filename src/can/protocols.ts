/**
 * Serial wire protocols spoken by USB-CAN adapters.
 *
 * Each codec is a pure byte-in / frame-out state machine with no I/O, so it
 * can be tested without hardware and fed from any byte source (Web Serial,
 * a file, a test fixture).
 */

import type { CanFrame } from "./trc";

export type ProtocolName = "binary" | "slcan";

export interface FrameCodec {
  readonly name: ProtocolName;
  /** Bytes to write after opening the port, before frames flow. */
  init(): Uint8Array[];
  /** Bytes to write before closing the port. */
  shutdown(): Uint8Array[];
  /** Consume a chunk of received bytes and return any complete frames. */
  feed(chunk: Uint8Array): CanFrame[];
  encode(frame: CanFrame): Uint8Array;
}

// ---------------------------------------------------------------------------
// Binary protocol: AA [0xC0|DLC] ID_LE[2] DATA[DLC] 55
// Port of think_diag.can.BinarySerialBus. The adapter streams frames on its
// own at power-on, so there is no init sequence.
// ---------------------------------------------------------------------------

const START = 0xaa;
const END = 0x55;

export class BinaryCodec implements FrameCodec {
  readonly name = "binary" as const;
  private buf: number[] = [];

  init(): Uint8Array[] {
    return [];
  }

  shutdown(): Uint8Array[] {
    return [];
  }

  feed(chunk: Uint8Array): CanFrame[] {
    for (const b of chunk) this.buf.push(b);
    const frames: CanFrame[] = [];
    for (let f = this.next(); f; f = this.next()) frames.push(f);
    return frames;
  }

  private next(): CanFrame | null {
    const buf = this.buf;
    while (buf.length >= 5) {
      const idx = buf.indexOf(START);
      if (idx === -1) {
        buf.length = 0;
        return null;
      }
      if (idx) buf.splice(0, idx);
      if (buf.length < 2) return null;
      const dlc = buf[1] & 0x0f;
      const frameLen = 5 + dlc;
      if (buf.length < frameLen) return null;
      if (buf[frameLen - 1] !== END) {
        buf.shift(); // resync past this AA byte
        continue;
      }
      const id = buf[2] | (buf[3] << 8);
      const data = Uint8Array.from(buf.slice(4, 4 + dlc));
      buf.splice(0, frameLen);
      return { id, data };
    }
    return null;
  }

  encode(frame: CanFrame): Uint8Array {
    return Uint8Array.from([
      START,
      0xc0 | frame.data.length,
      frame.id & 0xff,
      (frame.id >> 8) & 0xff,
      ...frame.data,
      END,
    ]);
  }
}

// ---------------------------------------------------------------------------
// SLCAN (Lawicel ASCII): tIIILDD..\r  /  TIIIIIIIILDD..\r
// Same open sequence python-can's slcan interface sends.
// ---------------------------------------------------------------------------

/** SLCAN "Sn" bitrate codes. */
export const SLCAN_BITRATES: Record<number, string> = {
  10_000: "S0",
  20_000: "S1",
  50_000: "S2",
  100_000: "S3",
  125_000: "S4",
  250_000: "S5",
  500_000: "S6",
  750_000: "S7",
  1_000_000: "S8",
};

const ascii = (s: string) => new TextEncoder().encode(s);

export class SlcanCodec implements FrameCodec {
  readonly name = "slcan" as const;
  private line = "";

  constructor(private readonly bitrate = 500_000) {
    if (!(bitrate in SLCAN_BITRATES)) throw new Error(`Unsupported SLCAN bitrate ${bitrate}`);
  }

  init(): Uint8Array[] {
    // Close first in case the channel was left open by a previous session.
    return [ascii("C\r"), ascii(`${SLCAN_BITRATES[this.bitrate]}\r`), ascii("O\r")];
  }

  shutdown(): Uint8Array[] {
    return [ascii("C\r")];
  }

  feed(chunk: Uint8Array): CanFrame[] {
    const frames: CanFrame[] = [];
    for (const b of chunk) {
      // CR terminates a frame; BEL (0x07) is the adapter's error reply.
      if (b === 0x0d || b === 0x0a || b === 0x07) {
        const f = parseSlcanLine(this.line);
        if (f) frames.push(f);
        this.line = "";
      } else if (this.line.length < 64) {
        this.line += String.fromCharCode(b);
      } else {
        this.line = ""; // runaway garbage: drop and resync on next CR
      }
    }
    return frames;
  }

  encode(frame: CanFrame): Uint8Array {
    const hex = Array.from(frame.data, (b) => b.toString(16).toUpperCase().padStart(2, "0"));
    const ext = frame.id > 0x7ff;
    const id = frame.id.toString(16).toUpperCase().padStart(ext ? 8 : 3, "0");
    return ascii(`${ext ? "T" : "t"}${id}${frame.data.length}${hex.join("")}\r`);
  }
}

/** Parse one SLCAN data-frame line (without its CR). Remote frames and acks return null. */
export function parseSlcanLine(line: string): CanFrame | null {
  const kind = line[0];
  if (kind !== "t" && kind !== "T") return null;
  const idLen = kind === "t" ? 3 : 8;
  const id = parseInt(line.slice(1, 1 + idLen), 16);
  const dlc = parseInt(line[1 + idLen], 16);
  if (Number.isNaN(id) || Number.isNaN(dlc) || dlc > 8) return null;
  const hex = line.slice(2 + idLen, 2 + idLen + dlc * 2);
  if (hex.length !== dlc * 2 || !/^[0-9A-Fa-f]*$/.test(hex)) return null;
  // Any trailing chars are an optional timestamp, which we ignore.
  const data = new Uint8Array(dlc);
  for (let i = 0; i < dlc; i++) data[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return { id, data };
}

/** Count well-formed AA [0xC0|DLC] ID ID DATA 55 frames in `sample`. */
export function countBinaryFrames(sample: Uint8Array): number {
  let count = 0;
  let i = sample.indexOf(START);
  while (i >= 0 && i < sample.length - 4) {
    const info = sample[i + 1];
    const dlc = info & 0x0f;
    const end = i + 4 + dlc;
    if ((info & 0xc0) === 0xc0 && dlc <= 8 && end < sample.length && sample[end] === END) {
      count++;
      i = sample.indexOf(START, end + 1);
    } else {
      i = sample.indexOf(START, i + 1);
    }
  }
  return count;
}

/** Binary frames a sniffed sample must hold before it counts as binary. */
export const MIN_BINARY_FRAMES = 3;

/**
 * Port of detect_bus_protocol: the binary adapter streams AA…55 frames
 * unprompted, so a sample holding several well-formed frames means binary.
 * Stray 0xAA/0x55 bytes, as a wrong serial rate produces, do not count.
 * Anything else (including silence) is treated as SLCAN.
 */
export function detectProtocol(sample: Uint8Array): ProtocolName {
  return countBinaryFrames(sample) >= MIN_BINARY_FRAMES ? "binary" : "slcan";
}

/**
 * Serial rates to try when the requested one shows no binary frames. The
 * macOS CH340 driver does not hit 2 Mbaud exactly: a USB-CAN analyzer that
 * streams at "2 Mbaud" only reads cleanly when 4 Mbaud is requested.
 */
export const BINARY_BAUD_CANDIDATES = [2_000_000, 4_000_000, 1_000_000, 115_200];

/** The requested rate first, then the other candidates. */
export function baudProbeOrder(requested: number): number[] {
  return [requested, ...BINARY_BAUD_CANDIDATES.filter((b) => b !== requested)];
}

export function createCodec(name: ProtocolName, bitrate = 500_000): FrameCodec {
  return name === "binary" ? new BinaryCodec() : new SlcanCodec(bitrate);
}
