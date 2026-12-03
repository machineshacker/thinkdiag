/**
 * Fault status view: BMS contactor/error codes, the CDCM PTC latch, related
 * active faults, and the BMS and CDCM resets.
 *
 * Reset buttons follow the TUI's gating (BMS: Service Category Fault; CDCM:
 * PTC latch reasons present), need a live adapter, and take two presses:
 * the first arms and names the frame, the second (within ARM_MS) sends.
 */

import { formatValue, hexId } from "../can/format";
import { BMS_RESET_DATA, BMS_RESET_ID } from "../faults/bmsCodes";
import { CDCM_DIAG_REQ_ID, CDCM_RESET_DATA } from "../faults/cdcm";
import type { BmsCode, CarFaultState, FaultCategory } from "../faults/carStatus";
import type { LogLine, ResetController } from "../faults/resets";
import type { SignalAlert } from "../state/store";
import { hexBytes } from "../can/format";

export const ARM_MS = 5000;

export type LinkMode = "live" | "trace" | "offline";

const CATEGORY_LABEL: Record<FaultCategory, string> = {
  ok: "OK",
  service: "Service fault",
  "key-cycle": "Key-cycle fault",
  other: "Fault",
};

const CATEGORY_HINT: Record<FaultCategory, string> = {
  ok: "",
  service: "Service category fault: it stays until the BMS reset (0x61E) clears it.",
  "key-cycle": "Key-cycle fault: it clears when the key is turned off and on again, once the cause has gone.",
  other: "",
};

interface ResetButton {
  el: HTMLButtonElement;
  label: string;
  confirmLabel: string;
  armedUntil: number;
  timer: ReturnType<typeof setTimeout> | null;
}

export class FaultPanel {
  private readonly el: Record<string, HTMLElement> = {};
  private readonly bmsBtn: ResetButton;
  private readonly cdcmBtn: ResetButton;
  private last: { state: CarFaultState; link: LinkMode; related: SignalAlert[] } | null = null;

  constructor(
    root: HTMLElement,
    private readonly resets: ResetController,
    private readonly now: () => number = () => Date.now(),
  ) {
    root.innerHTML = `
      <div class="fs-banner" data-mode="nodata">
        <span class="fs-banner-tag"></span><span class="fs-banner-text"></span>
      </div>
      <aside class="fs-danger" role="note" aria-labelledby="fs-danger-h">
        <h2 class="fs-danger-head" id="fs-danger-h">⚠ Danger · High voltage · Read before resetting</h2>
        <p>
          The Think City traction pack runs at several hundred volts DC. That can kill, and a
          contact does not need to be long to do it. These resets tell the BMS it may close the
          main contactors and put that voltage back on the HV cables, the PCU, charger and heater.
        </p>
        <ul>
          <li>A latched fault is often the car protecting itself. Find and fix the cause first.
            Resetting over a real fault (isolation, HV fuse, damaged cable, cell fault) can
            cause fire, pack damage or electric shock.</li>
          <li>Nobody may be touching or working on any HV part, connector or the pack when you
            press reset. Keep HV covers on and orange cables connected and undamaged.</li>
          <li>Work on HV systems only if you are trained for it, with the right PPE and insulated
            tools, and follow lock-out procedures.</li>
          <li>This tool is unofficial and comes with no warranty. Think Global went bankrupt in
            2011, so there is no manufacturer support. You use it at your own risk.</li>
        </ul>
      </aside>
      <div class="fs-grid">
        <section class="fs-card" aria-labelledby="fs-bms-h">
          <h2 class="lc-head h-data" id="fs-bms-h">BMS · EDL_Data00 <span class="hex">0x610</span></h2>
          <dl class="fs-codes">
            <dt>Contactor conditions</dt><dd class="fs-contactor"></dd>
            <dt>Highest error reason</dt><dd class="fs-err"></dd>
          </dl>
          <p class="fs-hint fs-bms-hint"></p>
          <div class="fs-reset">
            <button type="button" class="pill fs-reset-btn" id="bms-reset"></button>
            <p class="fs-gate fs-bms-gate"></p>
            <ol class="fs-log fs-bms-log" aria-live="polite"></ol>
          </div>
        </section>

        <section class="fs-card" aria-labelledby="fs-cdcm-h">
          <h2 class="lc-head h-data" id="fs-cdcm-h">CDCM · PTC heater latch</h2>
          <ul class="fs-reasons"></ul>
          <p class="fs-hint">
            The CDCM latches "HV missing" when the heater reports no HV while the contactors are
            closed, and makes the BMS open them (PTC Heater Fault). The reset clears the latch on
            0x776, then sends the BMS reset. If it comes straight back, check the PTC HV fuse,
            connector and harness, or the heater, before trying again: each re-latch opens the
            contactors again.
          </p>
          <div class="fs-reset">
            <button type="button" class="pill fs-reset-btn" id="cdcm-reset"></button>
            <p class="fs-gate fs-cdcm-gate"></p>
            <ol class="fs-log fs-cdcm-log" aria-live="polite"></ol>
          </div>
        </section>

        <section class="fs-card fs-related" aria-labelledby="fs-rel-h">
          <h2 class="lc-head h-fault" id="fs-rel-h">BMS &amp; CDCM faults <span class="count fs-rel-count">0</span></h2>
          <ul class="alert-list fs-rel-list"></ul>
        </section>
      </div>`;

    for (const cls of [
      "fs-banner", "fs-banner-tag", "fs-banner-text", "fs-contactor", "fs-err", "fs-bms-hint",
      "fs-bms-gate", "fs-bms-log", "fs-reasons", "fs-cdcm-gate", "fs-cdcm-log", "fs-rel-count",
      "fs-rel-list",
    ]) {
      this.el[cls] = root.querySelector(`.${cls}`)!;
    }

    this.bmsBtn = this.makeButton(
      root.querySelector("#bms-reset")!,
      "Reset BMS",
      `Confirm: send ${hexId(BMS_RESET_ID)} ${hexBytes(BMS_RESET_DATA)}`,
      () => this.resets.startBmsReset(),
    );
    this.cdcmBtn = this.makeButton(
      root.querySelector("#cdcm-reset")!,
      "Reset CDCM + BMS",
      `Confirm: send ${hexId(CDCM_DIAG_REQ_ID)} ${hexBytes(CDCM_RESET_DATA)}`,
      () => this.resets.startCdcmReset(),
    );
  }

  update(state: CarFaultState, link: LinkMode, related: SignalAlert[]): void {
    this.last = { state, link, related };
    this.renderBanner(state);
    this.el["fs-contactor"].replaceChildren(codeView(state.contactor));
    this.el["fs-err"].replaceChildren(codeView(state.errReason));
    const hint =
      CATEGORY_HINT[state.contactor?.category ?? "ok"] ||
      (state.errReason?.category === "service" ? CATEGORY_HINT.service : "");
    this.el["fs-bms-hint"].textContent = hint;
    this.el["fs-bms-hint"].hidden = !hint;

    this.el["fs-reasons"].innerHTML = state.cdcmReasons.length
      ? state.cdcmReasons.map((r) => `<li>${escapeHtml(r)}</li>`).join("")
      : `<li class="empty">No PTC latch</li>`;

    // BMS reset: needed for a service fault (TUI gating), or to retry a failed one.
    const r = this.resets;
    const bmsBusy = r.bmsStage === "sending" || r.cdcmBusy;
    const bmsGate = gateReason(link, state.needsBmsReset, "No service category fault: the BMS reset isn't needed.");
    this.setButton(this.bmsBtn, bmsGate === null && !bmsBusy, r.bmsStage === "sending" ? "Sending reset…" : null);
    this.el["fs-bms-gate"].textContent = bmsBusy && r.cdcmBusy ? "CDCM reset in progress." : (bmsGate ?? "");
    renderLog(this.el["fs-bms-log"], r.bmsLog);

    const cdcmGate = gateReason(link, state.cdcmReasons.length > 0, "No PTC latch: the CDCM reset isn't needed.");
    const cdcmBusyLabel =
      r.cdcmStage === "cdcm" || r.cdcmStage === "cdcm-reply"
        ? "Clearing CDCM latch…"
        : r.cdcmStage === "bms" || r.cdcmStage === "bms-reply"
          ? "Resetting BMS…"
          : null;
    this.setButton(this.cdcmBtn, cdcmGate === null && !r.cdcmBusy && r.bmsStage !== "sending", cdcmBusyLabel);
    this.el["fs-cdcm-gate"].textContent = cdcmGate ?? "";
    renderLog(this.el["fs-cdcm-log"], r.cdcmLog);

    this.el["fs-rel-count"].textContent = String(related.length);
    this.el["fs-rel-list"].innerHTML = related.length
      ? related
          .map(
            (a) =>
              `<li title="${escapeHtml(a.message)}"><div class="sig">${hexId(a.id)} ${escapeHtml(a.signal)}</div>` +
              `<div>${escapeHtml(formatValue(a.value))}</div></li>`,
          )
          .join("")
      : `<li class="empty">None active</li>`;
  }

  /** Re-render with the last inputs (e.g. after a reset state change). */
  refresh(): void {
    if (this.last) this.update(this.last.state, this.last.link, this.last.related);
  }

  private renderBanner(state: CarFaultState): void {
    const banner = this.el["fs-banner"];
    if (!state.haveBms && !state.cdcmReasons.length) {
      banner.dataset.mode = "nodata";
      this.el["fs-banner-tag"].textContent = "No data";
      this.el["fs-banner-text"].textContent = "No EDL_Data00 (0x610) received yet.";
    } else if (state.faultMode) {
      banner.dataset.mode = "fault";
      this.el["fs-banner-tag"].textContent = "Fault mode";
      const parts: string[] = [];
      if (state.contactor && state.contactor.category !== "ok") parts.push(state.contactor.description);
      if (state.cdcmReasons.length) parts.push("CDCM PTC heater latch set");
      this.el["fs-banner-text"].textContent = parts.join(" · ") || "BMS service fault";
    } else {
      banner.dataset.mode = "ok";
      this.el["fs-banner-tag"].textContent = "Normal";
      this.el["fs-banner-text"].textContent = "The BMS reports no contactor fault and the CDCM has no PTC latch.";
    }
  }

  private makeButton(el: HTMLButtonElement, label: string, confirmLabel: string, run: () => void): ResetButton {
    const btn: ResetButton = { el, label, confirmLabel, armedUntil: 0, timer: null };
    el.textContent = label;
    el.addEventListener("click", () => {
      if (el.disabled) return;
      if (this.now() < btn.armedUntil) {
        this.disarm(btn);
        run();
        return;
      }
      btn.armedUntil = this.now() + ARM_MS;
      el.classList.add("armed");
      el.textContent = confirmLabel;
      btn.timer = setTimeout(() => {
        this.disarm(btn);
        this.refresh();
      }, ARM_MS);
    });
    return btn;
  }

  private disarm(btn: ResetButton): void {
    btn.armedUntil = 0;
    if (btn.timer) clearTimeout(btn.timer);
    btn.timer = null;
    btn.el.classList.remove("armed");
  }

  private setButton(btn: ResetButton, enabled: boolean, busyLabel: string | null): void {
    btn.el.disabled = !enabled;
    if (!enabled) this.disarm(btn);
    if (busyLabel) btn.el.textContent = busyLabel;
    else if (!btn.el.classList.contains("armed")) btn.el.textContent = btn.label;
  }
}

function gateReason(link: LinkMode, needed: boolean, notNeeded: string): string | null {
  if (link === "trace") return "Trace playback: resets need a live adapter.";
  if (link === "offline") return "Connect an adapter to reset.";
  return needed ? null : notNeeded;
}

function codeView(code: BmsCode | null): Node {
  const span = document.createElement("span");
  if (!code) {
    span.className = "empty";
    span.textContent = "–";
    return span;
  }
  span.innerHTML =
    `<span class="fs-code">${code.code}</span> ${escapeHtml(code.description)} ` +
    `<span class="fs-badge" data-cat="${code.category}">${CATEGORY_LABEL[code.category]}</span>`;
  return span;
}

function renderLog(ol: HTMLElement, lines: LogLine[]): void {
  ol.innerHTML = lines.map((l) => `<li data-tone="${l.tone}">${escapeHtml(l.text)}</li>`).join("");
  ol.hidden = lines.length === 0;
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}
