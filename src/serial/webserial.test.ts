import { afterEach, describe, expect, it, vi } from "vitest";
import { SerialCanAdapter } from "./webserial";

const frame = (id: number) => [0xaa, 0xc8, id & 0xff, id >> 8, 1, 2, 3, 4, 5, 6, 7, 8, 0x55];
const STREAM = Uint8Array.from([...frame(0x251), ...frame(0x301), ...frame(0x302), ...frame(0x303)]);
// What a CH340 analyzer looks like at the wrong rate: steady bytes, no frames.
const GARBAGE = Uint8Array.from(Array.from({ length: 64 }, (_, i) => [0xb8, 0x0a, 0xd2, 0x88][i % 4]));

/** A fake SerialPort whose output depends on the rate it is opened at. */
class FakePort extends EventTarget {
  opened: number[] = [];
  readable: ReadableStream<Uint8Array> | null = null;
  writable = new WritableStream<Uint8Array>();

  constructor(private readonly output: (baud: number) => Uint8Array | null) {
    super();
  }

  async open({ baudRate }: { baudRate: number }) {
    this.opened.push(baudRate);
    const bytes = this.output(baudRate);
    this.readable = new ReadableStream<Uint8Array>({
      start(c) {
        if (bytes) c.enqueue(bytes); // null: a silent port, reads never resolve
      },
    });
  }

  async close() {
    this.readable = null;
  }

  getInfo() {
    return { usbVendorId: 0x1a86, usbProductId: 0x7523 };
  }
}

function useFakePort(port: FakePort) {
  vi.stubGlobal("navigator", { serial: { requestPort: async () => port } });
}

afterEach(() => vi.unstubAllGlobals());

describe("SerialCanAdapter auto-detect", () => {
  it("keeps the requested rate when binary frames arrive", async () => {
    const port = new FakePort(() => STREAM);
    useFakePort(port);
    const adapter = new SerialCanAdapter();
    const ids: number[] = [];
    adapter.onFrames = (fs) => ids.push(...fs.map((f) => f.id));
    const info = await adapter.connect({ baudRate: 2_000_000, protocol: "auto" });
    expect(info).toMatchObject({ protocol: "binary", baudRate: 2_000_000 });
    expect(port.opened).toEqual([2_000_000]);
    expect(ids).toEqual([0x251, 0x301, 0x302, 0x303]);
    await adapter.disconnect();
  });

  it("finds the rate a macOS CH340 needs when the requested one reads garbage", async () => {
    const port = new FakePort((baud) => (baud === 4_000_000 ? STREAM : GARBAGE));
    useFakePort(port);
    const adapter = new SerialCanAdapter();
    const info = await adapter.connect({ baudRate: 2_000_000, protocol: "auto" });
    expect(info).toMatchObject({ protocol: "binary", baudRate: 4_000_000 });
    expect(port.opened).toEqual([2_000_000, 4_000_000]);
    await adapter.disconnect();
  });

  it("treats a silent port as SLCAN at the requested rate", async () => {
    const port = new FakePort(() => null);
    useFakePort(port);
    const adapter = new SerialCanAdapter();
    const info = await adapter.connect({ baudRate: 115_200, protocol: "auto" });
    expect(info).toMatchObject({ protocol: "slcan", baudRate: 115_200 });
    expect(port.opened).toEqual([115_200]);
    await adapter.disconnect();
  });
});
