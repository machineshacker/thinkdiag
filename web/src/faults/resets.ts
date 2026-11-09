/**
 * BMS and CDCM reset sequences, ported from the TUI (ThinkDiagApp
 * _send_bms_reset / _start_cdcm_reset and friends).
 *
 * BMS reset:   TX 0x61E 04 11 00…  ->  RX 0x61F 04 11 AA 00…
 * CDCM reset:  TX 0x776 03 14 FF 00…  ->  RX 0x77E 03 54 FF 00 (latch cleared)
 *              then the BMS reset above, which clears the PTC Heater Fault.
 *
 * I/O is injected (send, timers), so the state machine runs the same in the
 * page and in tests.  Feed every received frame to onFrame().
 */

import { hexBytes } from "../can/format";
import type { CanFrame } from "../can/trc";
import {
  BMS_RESET_ACK_DATA,
  BMS_RESET_ACK_ID,
  BMS_RESET_DATA,
  BMS_RESET_ID,
  EDL_DATA00_ID,
} from "./bmsCodes";
import {
  CDCM_DIAG_REQ_ID,
  CDCM_DIAG_RESP_ID,
  CDCM_ERROR_ID,
  CDCM_PTC_ID,
  CDCM_RESET_DATA,
  parseCdcmResetResponse,
  RESET_TIMEOUT_S,
} from "./cdcm";

/** Frames whose pre-reset values must not raise the CDCM fault again. */
export const CDCM_RESET_FORGET_IDS = [CDCM_ERROR_ID, CDCM_PTC_ID, EDL_DATA00_ID];

export type BmsStage = "idle" | "sending" | "done" | "failed";
/** As in the TUI: cdcm -> cdcm-reply -> bms -> bms-reply -> done | failed. */
export type CdcmStage = "idle" | "cdcm" | "cdcm-reply" | "bms" | "bms-reply" | "done" | "failed";

const CDCM_BUSY = new Set<CdcmStage>(["cdcm", "cdcm-reply", "bms", "bms-reply"]);

export type Tone = "info" | "ok" | "error";

export interface LogLine {
  text: string;
  tone: Tone;
}

export interface ResetIo {
  send(frame: CanFrame): Promise<void>;
  setTimeout(fn: () => void, ms: number): unknown;
  /** Drop the latest frames for these IDs (CDCM reset done). */
  forget(ids: number[]): void;
}

const tx = (id: number, data: Uint8Array) => `TX ${hex(id)} ${hexBytes(data)}`;
const rx = (id: number, data: Uint8Array) => `RX ${hex(id)} ${hexBytes(data)}`;
const hex = (id: number) => "0x" + id.toString(16).toUpperCase().padStart(3, "0");
const equal = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((x, i) => x === b[i]);

export class ResetController {
  bmsStage: BmsStage = "idle";
  bmsLog: LogLine[] = [];
  cdcmStage: CdcmStage = "idle";
  cdcmLog: LogLine[] = [];

  private bmsAttempt = 0;
  private cdcmAttempt = 0;

  /** Called after every state change. */
  onChange: () => void = () => {};

  constructor(private readonly io: ResetIo) {}

  get cdcmBusy(): boolean {
    return CDCM_BUSY.has(this.cdcmStage);
  }

  // ---------------------------------------------------------------- BMS ----

  /** Send the 0x61E reset and wait for the 0x61F ack. */
  startBmsReset(): void {
    if (this.bmsStage === "sending" || this.cdcmBusy) return;
    const attempt = ++this.bmsAttempt;
    this.bmsStage = "sending";
    this.bmsLog = [{ text: `${tx(BMS_RESET_ID, BMS_RESET_DATA)}  waiting for ack on ${hex(BMS_RESET_ACK_ID)}…`, tone: "info" }];
    this.changed();
    this.io.send({ id: BMS_RESET_ID, data: BMS_RESET_DATA }).catch((err) => {
      if (attempt === this.bmsAttempt) this.bmsFailed(`Could not send ${hex(BMS_RESET_ID)}: ${errorText(err)}`);
    });
    // The TUI waits indefinitely; a timeout keeps the button from sticking.
    this.io.setTimeout(() => {
      if (attempt === this.bmsAttempt && this.bmsStage === "sending") {
        this.bmsFailed(`No ack from the BMS on ${hex(BMS_RESET_ACK_ID)}. Press again to retry.`);
      }
    }, RESET_TIMEOUT_S * 1000);
  }

  private bmsAck(data: Uint8Array): void {
    this.bmsStage = "done";
    this.bmsLog.push({ text: `${rx(BMS_RESET_ACK_ID, data)}  Reset successful.`, tone: "ok" });
    this.changed();
    // The TUI re-opens its view after 5 s to show the cleared status.
    const attempt = this.bmsAttempt;
    this.io.setTimeout(() => {
      if (attempt === this.bmsAttempt && this.bmsStage === "done") {
        this.bmsStage = "idle";
        this.changed();
      }
    }, 5000);
  }

  private bmsFailed(message: string): void {
    this.bmsStage = "failed";
    this.bmsLog.push({ text: message, tone: "error" });
    this.changed();
  }

  // --------------------------------------------------------------- CDCM ----

  /** Step 1: send ClearDiagnosticInformation to the CDCM on 0x776. */
  startCdcmReset(): void {
    if (this.cdcmBusy || this.bmsStage === "sending") return;
    this.cdcmAttempt++;
    this.cdcmStage = "cdcm";
    this.cdcmLog = [
      { text: `${tx(CDCM_DIAG_REQ_ID, CDCM_RESET_DATA)}  waiting for confirmation on ${hex(CDCM_DIAG_RESP_ID)}…`, tone: "info" },
    ];
    this.changed();
    this.sendCdcmFrame(CDCM_DIAG_REQ_ID, CDCM_RESET_DATA);
    this.armCdcmTimeout(
      "cdcm",
      `No reply from the CDCM on ${hex(CDCM_DIAG_RESP_ID)}. Is it powered (key in Run, or charging)?`,
    );
  }

  /** Step 2: the CDCM answered; on success send the BMS reset 0x61E. */
  private cdcmReply(ok: boolean, data: Uint8Array): void {
    const line = rx(CDCM_DIAG_RESP_ID, data);
    if (!ok) {
      this.cdcmFailed(`${line}  The CDCM rejected the request.`);
      return;
    }
    this.cdcmStage = "bms";
    this.cdcmLog.push(
      { text: `${line}  CDCM latch cleared.`, tone: "ok" },
      { text: `${tx(BMS_RESET_ID, BMS_RESET_DATA)}  waiting for BMS ack on ${hex(BMS_RESET_ACK_ID)}…`, tone: "info" },
    );
    this.changed();
    this.sendCdcmFrame(BMS_RESET_ID, BMS_RESET_DATA);
    this.armCdcmTimeout(
      "bms",
      `The CDCM latch is cleared, but the BMS did not ack the reset on ${hex(BMS_RESET_ACK_ID)}. Press again to retry.`,
    );
  }

  /** Step 3: BMS acked.  Drop pre-reset frames so only fresh ones can raise the fault again. */
  private cdcmBmsAck(data: Uint8Array): void {
    this.cdcmStage = "done";
    this.io.forget(CDCM_RESET_FORGET_IDS);
    this.cdcmLog.push(
      { text: `${rx(BMS_RESET_ACK_ID, data)}  CDCM and BMS reset complete.`, tone: "ok" },
      {
        text: "Put the car in Run and watch for ~10 s: if PTCHVMissing comes back, the heater still sees no HV.",
        tone: "info",
      },
    );
    this.changed();
  }

  /**
   * Call with the current CDCM fault reasons after each update.  Fresh frames
   * reporting the fault after a completed reset mean it came back.
   */
  checkCdcmRelatch(reasons: string[]): void {
    if (reasons.length && this.cdcmStage === "done") {
      this.cdcmStage = "idle";
      this.cdcmLog.push({
        text:
          "The fault came back after the reset. The PTC heater still reports HV missing. Check the " +
          "PTC HV fuse, connector and harness, or the heater, before resetting again.",
        tone: "error",
      });
      this.changed();
    }
  }

  private sendCdcmFrame(id: number, data: Uint8Array): void {
    this.io.send({ id, data }).catch((err) => this.cdcmFailed(`Could not send ${hex(id)}: ${errorText(err)}`));
  }

  private armCdcmTimeout(stage: CdcmStage, message: string): void {
    const attempt = this.cdcmAttempt;
    this.io.setTimeout(() => {
      if (attempt === this.cdcmAttempt && this.cdcmStage === stage) this.cdcmFailed(message);
    }, RESET_TIMEOUT_S * 1000);
  }

  private cdcmFailed(message: string): void {
    if (this.cdcmStage === "done" || this.cdcmStage === "failed") return;
    this.cdcmStage = "failed";
    this.cdcmLog.push({ text: message, tone: "error" });
    this.changed();
  }

  // ------------------------------------------------------------- frames ----

  /** Pick out the 0x77E and 0x61F replies of a running reset. */
  onFrame(frame: CanFrame): void {
    if (this.cdcmStage === "cdcm" && frame.id === CDCM_DIAG_RESP_ID) {
      const ok = parseCdcmResetResponse(frame.data);
      if (ok !== null) {
        this.cdcmStage = "cdcm-reply";
        this.cdcmReply(ok, frame.data);
      }
      return;
    }
    if (frame.id === BMS_RESET_ACK_ID && equal(frame.data, BMS_RESET_ACK_DATA)) {
      if (this.cdcmStage === "bms") {
        this.cdcmStage = "bms-reply";
        this.cdcmBmsAck(frame.data);
      } else if (this.bmsStage === "sending") {
        this.bmsAck(frame.data);
      }
    }
  }

  private changed(): void {
    this.onChange();
  }
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}
