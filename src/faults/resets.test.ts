import { beforeEach, describe, expect, it } from "vitest";
import type { CanFrame } from "../can/trc";
import { BMS_RESET_ACK_DATA, BMS_RESET_ACK_ID, BMS_RESET_DATA, BMS_RESET_ID } from "./bmsCodes";
import { CDCM_DIAG_REQ_ID, CDCM_DIAG_RESP_ID, CDCM_RESET_DATA, RESET_TIMEOUT_S } from "./cdcm";
import { CDCM_RESET_FORGET_IDS, ResetController } from "./resets";

const b = (...x: number[]) => Uint8Array.from(x);
const CDCM_OK = b(0x03, 0x54, 0xff, 0x00, 0, 0, 0, 0);
const CDCM_REJECT = b(0x03, 0x7f, 0x14, 0x22, 0, 0, 0, 0);

/** Fake I/O: records sends, runs timers on demand. */
function setup(opts: { sendFails?: boolean } = {}) {
  const sent: CanFrame[] = [];
  const forgotten: number[][] = [];
  let timers: { at: number; fn: () => void }[] = [];
  let clock = 0;
  const r = new ResetController({
    send: async (f) => {
      if (opts.sendFails) throw new Error("port closed");
      sent.push(f);
    },
    setTimeout: (fn, ms) => timers.push({ at: clock + ms, fn }),
    forget: (ids) => forgotten.push(ids),
  });
  let changes = 0;
  r.onChange = () => changes++;
  const advance = (ms: number) => {
    clock += ms;
    const due = timers.filter((t) => t.at <= clock);
    timers = timers.filter((t) => t.at > clock);
    for (const t of due) t.fn();
  };
  const flush = () => new Promise((res) => setTimeout(res, 0));
  return { r, sent, forgotten, advance, flush, changes: () => changes };
}

describe("BMS reset", () => {
  let t: ReturnType<typeof setup>;
  beforeEach(() => (t = setup()));

  it("sends 0x61E and succeeds on the 0x61F ack", () => {
    t.r.startBmsReset();
    expect(t.sent).toEqual([{ id: BMS_RESET_ID, data: BMS_RESET_DATA }]);
    expect(t.r.bmsStage).toBe("sending");
    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: BMS_RESET_ACK_DATA });
    expect(t.r.bmsStage).toBe("done");
    expect(t.r.bmsLog.at(-1)?.tone).toBe("ok");
    // Back to idle after 5 s, like the TUI re-opening its view.
    t.advance(5000);
    expect(t.r.bmsStage).toBe("idle");
  });

  it("ignores a 0x61F with the wrong payload", () => {
    t.r.startBmsReset();
    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: b(0x04, 0x11, 0x00, 0, 0, 0, 0, 0) });
    expect(t.r.bmsStage).toBe("sending");
  });

  it("ignores an ack nobody asked for", () => {
    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: BMS_RESET_ACK_DATA });
    expect(t.r.bmsStage).toBe("idle");
  });

  it("fails after the timeout without an ack", () => {
    t.r.startBmsReset();
    t.advance(RESET_TIMEOUT_S * 1000);
    expect(t.r.bmsStage).toBe("failed");
    expect(t.r.bmsLog.at(-1)?.text).toMatch(/No ack from the BMS on 0x61F/);
  });

  it("a stale timeout from an earlier attempt doesn't fail a retry", () => {
    t.r.startBmsReset();
    t.advance(RESET_TIMEOUT_S * 1000); // attempt 1 fails
    t.r.startBmsReset();
    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: BMS_RESET_ACK_DATA });
    t.advance(RESET_TIMEOUT_S * 1000);
    expect(t.r.bmsStage).toBe("done");
  });

  it("fails when the frame can't be sent", async () => {
    const f = setup({ sendFails: true });
    f.r.startBmsReset();
    await f.flush();
    expect(f.r.bmsStage).toBe("failed");
    expect(f.r.bmsLog.at(-1)?.text).toMatch(/Could not send 0x61E: port closed/);
  });

  it("doesn't double-send while one is in flight", () => {
    t.r.startBmsReset();
    t.r.startBmsReset();
    expect(t.sent).toHaveLength(1);
  });
});

describe("CDCM reset", () => {
  let t: ReturnType<typeof setup>;
  beforeEach(() => (t = setup()));

  it("runs the full sequence: 0x776 -> 0x77E ok -> 0x61E -> 0x61F", () => {
    t.r.startCdcmReset();
    expect(t.sent).toEqual([{ id: CDCM_DIAG_REQ_ID, data: CDCM_RESET_DATA }]);
    expect(t.r.cdcmStage).toBe("cdcm");

    t.r.onFrame({ id: CDCM_DIAG_RESP_ID, data: CDCM_OK });
    expect(t.r.cdcmStage).toBe("bms");
    expect(t.sent.at(-1)).toEqual({ id: BMS_RESET_ID, data: BMS_RESET_DATA });

    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: BMS_RESET_ACK_DATA });
    expect(t.r.cdcmStage).toBe("done");
    expect(t.forgotten).toEqual([CDCM_RESET_FORGET_IDS]);
    expect(t.r.cdcmLog.map((l) => l.tone)).toEqual(["info", "ok", "info", "ok", "info"]);
    // The BMS-only reset wasn't involved.
    expect(t.r.bmsStage).toBe("idle");
    // Timers from finished stages don't fail it later.
    t.advance(RESET_TIMEOUT_S * 1000 * 2);
    expect(t.r.cdcmStage).toBe("done");
  });

  it("stops without a BMS reset when the CDCM rejects", () => {
    t.r.startCdcmReset();
    t.r.onFrame({ id: CDCM_DIAG_RESP_ID, data: CDCM_REJECT });
    expect(t.r.cdcmStage).toBe("failed");
    expect(t.sent).toHaveLength(1);
    expect(t.r.cdcmLog.at(-1)?.text).toMatch(/rejected/);
  });

  it("fails without a BMS reset when the CDCM doesn't reply", () => {
    t.r.startCdcmReset();
    t.advance(RESET_TIMEOUT_S * 1000);
    expect(t.r.cdcmStage).toBe("failed");
    expect(t.sent).toHaveLength(1);
    expect(t.r.cdcmLog.at(-1)?.text).toMatch(/Is it powered/);
  });

  it("reports the BMS step when the BMS doesn't ack", () => {
    t.r.startCdcmReset();
    t.r.onFrame({ id: CDCM_DIAG_RESP_ID, data: CDCM_OK });
    t.advance(RESET_TIMEOUT_S * 1000);
    expect(t.r.cdcmStage).toBe("failed");
    expect(t.r.cdcmLog.at(-1)?.text).toMatch(/latch is cleared, but the BMS did not ack/);
  });

  it("ignores unrelated 0x77E traffic while waiting", () => {
    t.r.startCdcmReset();
    t.r.onFrame({ id: CDCM_DIAG_RESP_ID, data: b(0x02, 0x50, 0x01, 0, 0, 0, 0, 0) });
    expect(t.r.cdcmStage).toBe("cdcm");
  });

  it("warns when the fault comes back after a completed reset", () => {
    t.r.startCdcmReset();
    t.r.onFrame({ id: CDCM_DIAG_RESP_ID, data: CDCM_OK });
    t.r.onFrame({ id: BMS_RESET_ACK_ID, data: BMS_RESET_ACK_DATA });
    t.r.checkCdcmRelatch([]); // fresh frames not in yet
    expect(t.r.cdcmStage).toBe("done");
    t.r.checkCdcmRelatch(["CDCM_Error: PTCHVMissing latched (EEPROM 0x0A)"]);
    expect(t.r.cdcmStage).toBe("idle");
    expect(t.r.cdcmLog.at(-1)?.text).toMatch(/fault came back/);
  });

  it("blocks a BMS-only reset while the CDCM sequence runs, and vice versa", () => {
    t.r.startCdcmReset();
    t.r.startBmsReset();
    expect(t.sent).toHaveLength(1);
    const u = setup();
    u.r.startBmsReset();
    u.r.startCdcmReset();
    expect(u.sent).toHaveLength(1);
  });
});
