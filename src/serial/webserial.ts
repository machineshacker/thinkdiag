/**
 * Web Serial transport for USB-CAN adapters.
 *
 * Opens the port, sniffs the first bytes to pick binary vs SLCAN (as
 * think_diag.can.detect_bus_protocol does), then pumps received bytes
 * through the codec and hands complete frames to `onFrames`.
 *
 * One reader is held for the life of the connection; detection is just the
 * first phase of the read loop, which avoids cancelling and re-acquiring the
 * stream.
 */

import {
  baudProbeOrder,
  countBinaryFrames,
  createCodec,
  MIN_BINARY_FRAMES,
  type FrameCodec,
  type ProtocolName,
} from "../can/protocols";
import type { CanFrame } from "../can/trc";

/** QinHeng/WCH CH340-family: the CANable clones think-diag supports. */
export const CH340_VID = 0x1a86;

/** How long to listen before deciding the adapter is SLCAN (which is silent until opened). */
const DETECT_MS = 1000;
const DETECT_BYTES = 128;

export interface ConnectOptions {
  baudRate: number;
  protocol: ProtocolName | "auto";
  /** CAN bitrate for SLCAN's "Sn" command. */
  canBitrate?: number;
  /** Only list CH340 adapters in the browser's port picker. */
  ch340Only?: boolean;
}

export interface ConnectionInfo {
  protocol: ProtocolName;
  baudRate: number;
  usbVendorId?: number;
  usbProductId?: number;
}

export class SerialCanAdapter {
  private port: SerialPort | null = null;
  private reader: ReadableStreamDefaultReader<Uint8Array> | null = null;
  private codec: FrameCodec | null = null;
  private closing = false;

  onFrames: (frames: CanFrame[]) => void = () => {};
  onClose: (error?: unknown) => void = () => {};

  static supported(): boolean {
    return typeof navigator !== "undefined" && "serial" in navigator;
  }

  get connected(): boolean {
    return this.port !== null;
  }

  /** Must be called from a user gesture (the browser shows a port picker). */
  async connect(opts: ConnectOptions): Promise<ConnectionInfo> {
    if (this.port) throw new Error("Already connected");
    const filters = opts.ch340Only ? [{ usbVendorId: CH340_VID }] : [];
    const port = await navigator.serial.requestPort({ filters });
    this.port = port;
    this.closing = false;
    port.addEventListener("disconnect", () => void this.close(new Error("Adapter unplugged")));

    let baudRate = opts.baudRate;
    let protocol: ProtocolName;
    let leftover: Uint8Array = new Uint8Array();
    if (opts.protocol === "auto") {
      ({ protocol, leftover, baudRate } = await this.probe(port, opts.baudRate));
    } else {
      protocol = opts.protocol;
      this.reader = await this.open(port, baudRate);
    }

    this.codec = createCodec(protocol, opts.canBitrate ?? 500_000);
    for (const cmd of this.codec.init()) await this.write(cmd);
    // Binary adapters were already streaming; don't drop what we sniffed.
    if (protocol === "binary" && leftover.length) this.emit(this.codec.feed(leftover));

    void this.readLoop(this.reader!, this.codec);

    const info = port.getInfo();
    return {
      protocol,
      baudRate,
      usbVendorId: info.usbVendorId,
      usbProductId: info.usbProductId,
    };
  }

  async send(frame: CanFrame): Promise<void> {
    if (!this.codec) throw new Error("Not connected");
    await this.write(this.codec.encode(frame));
  }

  async disconnect(): Promise<void> {
    await this.close();
  }

  /** Open the port at `baudRate` and take its reader. */
  private async open(
    port: SerialPort,
    baudRate: number,
  ): Promise<ReadableStreamDefaultReader<Uint8Array>> {
    // A large buffer matters at 2 Mbaud: the default 255 bytes overruns
    // whenever the main thread is busy rendering.
    await port.open({ baudRate, bufferSize: 1 << 16 });
    if (!port.readable) throw new Error("Port is not readable");
    return port.readable.getReader();
  }

  /**
   * Find the serial rate a binary analyzer streams at (see
   * BINARY_BAUD_CANDIDATES). Bytes without valid frames mean a wrong rate, so
   * the port is reopened at the next one; a silent port is SLCAN, which says
   * nothing until opened. Leaves the port open with `this.reader` held.
   */
  private async probe(
    port: SerialPort,
    requested: number,
  ): Promise<{ protocol: ProtocolName; leftover: Uint8Array; baudRate: number }> {
    for (const baudRate of baudProbeOrder(requested)) {
      this.reader = await this.open(port, baudRate);
      const sample = await this.sniff(this.reader);
      if (countBinaryFrames(sample) >= MIN_BINARY_FRAMES) {
        return { protocol: "binary", leftover: sample, baudRate };
      }
      if (baudRate === requested && sample.length === 0) {
        return { protocol: "slcan", leftover: sample, baudRate };
      }
      await this.reopenable(port);
    }
    this.reader = await this.open(port, requested);
    return { protocol: "slcan", leftover: new Uint8Array(), baudRate: requested };
  }

  /** Drop the reader and close the port so it can be opened at another rate. */
  private async reopenable(port: SerialPort): Promise<void> {
    this.pendingRead = null;
    try {
      await this.reader?.cancel();
      this.reader?.releaseLock();
    } catch {
      /* already released */
    }
    this.reader = null;
    await port.close();
  }

  /** Read what arrives within DETECT_MS (up to DETECT_BYTES). */
  private async sniff(reader: ReadableStreamDefaultReader<Uint8Array>): Promise<Uint8Array> {
    const chunks: Uint8Array[] = [];
    let total = 0;
    const deadline = performance.now() + DETECT_MS;
    while (total < DETECT_BYTES) {
      const remaining = deadline - performance.now();
      if (remaining <= 0) break;
      const read = reader.read();
      const result = await Promise.race([
        read,
        new Promise<"timeout">((r) => setTimeout(() => r("timeout"), remaining)),
      ]);
      if (result === "timeout") {
        // The read is still outstanding; hand it to the read loop so its
        // bytes (e.g. the first SLCAN frame after "O\r") aren't lost.
        this.pendingRead = read;
        break;
      }
      if (result.done) break;
      chunks.push(result.value);
      total += result.value.length;
    }
    return concat(chunks);
  }

  /** A read started during sniffing that the read loop must await first. */
  private pendingRead: Promise<ReadableStreamReadResult<Uint8Array>> | null = null;

  private async readLoop(
    reader: ReadableStreamDefaultReader<Uint8Array>,
    codec: FrameCodec,
  ): Promise<void> {
    try {
      for (;;) {
        const read = this.pendingRead ?? reader.read();
        this.pendingRead = null;
        const { value, done } = await read;
        if (done) break;
        if (value?.length) this.emit(codec.feed(value));
      }
      await this.close();
    } catch (err) {
      await this.close(err);
    }
  }

  private emit(frames: CanFrame[]): void {
    if (frames.length) this.onFrames(frames);
  }

  private async write(bytes: Uint8Array): Promise<void> {
    const writable = this.port?.writable;
    if (!writable) throw new Error("Port is not writable");
    const writer = writable.getWriter();
    try {
      await writer.write(bytes);
    } finally {
      writer.releaseLock();
    }
  }

  private async close(error?: unknown): Promise<void> {
    if (this.closing || !this.port) return;
    this.closing = true;
    const port = this.port;
    try {
      if (this.codec) for (const cmd of this.codec.shutdown()) await this.write(cmd);
    } catch {
      // Unplugged ports can't be written; closing still has to proceed.
    }
    try {
      await this.reader?.cancel();
      this.reader?.releaseLock();
    } catch {
      /* already released */
    }
    try {
      await port.close();
    } catch {
      /* already closed */
    }
    this.port = null;
    this.reader = null;
    this.codec = null;
    this.onClose(error);
  }
}

function concat(chunks: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
  let off = 0;
  for (const c of chunks) {
    out.set(c, off);
    off += c.length;
  }
  return out;
}
