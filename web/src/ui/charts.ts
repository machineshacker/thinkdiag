/**
 * Chart view: pick a group (Performance / Charge-discharge), a window, and
 * signals; each selected signal is drawn in its own panel (one Y axis per
 * panel) on a shared time axis.  Hovering any panel shows a crosshair and
 * the value at that time in every panel; in trace mode a click seeks.
 */

import type { Dbc } from "../can/dbc";
import { formatValue } from "../can/format";
import { buildPanel, formatClock, timeTicks, traceChartRange } from "../charts/panel";
import type { HistoryRecorder } from "../charts/recorder";
import { formatWindow } from "../charts/series";
import { CHART_GROUPS, graphableSignals, type ChartGroup, type ChartSignal } from "../dashboard/config";

export const WINDOWS_S = [30, 60, 300, 900, 1800, 3600, 10800, 21600];

const LABEL_W = 52; // y-axis label gutter
const PANEL_H = 110;
const PAD_Y = 8; // keeps the top/bottom tick labels inside the svg

export type ChartClock =
  | { kind: "live"; nowS: number }
  | { kind: "trace"; startS: number; endS: number; cursorS: number };

export class ChartView {
  private group: ChartGroup = CHART_GROUPS[0];
  private selected = new Map<string, Set<string>>();
  private windowS: number | "all" = 60;
  private hoverT: number | null = null;
  private signals: ChartSignal[] = [];
  private lastRange: [number, number] = [0, 1];
  private lastClock: ChartClock | null = null;

  private readonly controls: HTMLElement;
  private readonly chips: HTMLElement;
  private readonly panels: HTMLElement;
  private readonly axis: HTMLElement;

  onSeek: (tS: number) => void = () => {};

  constructor(
    root: HTMLElement,
    private readonly dbc: Dbc,
    private readonly history: HistoryRecorder,
  ) {
    root.innerHTML =
      `<div class="chart-controls"></div><div class="chart-chips"></div>` +
      `<div class="chart-panels" tabindex="0" aria-label="Charts"></div><div class="chart-axis"></div>`;
    this.controls = root.querySelector(".chart-controls")!;
    this.chips = root.querySelector(".chart-chips")!;
    this.panels = root.querySelector(".chart-panels")!;
    this.axis = root.querySelector(".chart-axis")!;

    for (const g of CHART_GROUPS) {
      const sigs = graphableSignals(dbc, g);
      this.selected.set(
        g.id,
        new Set(sigs.filter((s) => g.defaults.includes(s.signal)).map((s) => s.key)),
      );
    }

    this.panels.addEventListener("pointermove", (e) => {
      this.hoverT = this.timeAt(e);
      this.rerender();
    });
    this.panels.addEventListener("pointerleave", () => {
      this.hoverT = null;
      this.rerender();
    });
    this.panels.addEventListener("click", (e) => {
      const t = this.timeAt(e);
      if (t !== null && this.lastClock?.kind === "trace") this.onSeek(t);
    });

    this.setGroup(this.group.id);
  }

  /** Trace mode defaults to the whole trace; live to the last minute. */
  setTraceMode(trace: boolean): void {
    this.windowS = trace ? "all" : 60;
    this.hoverT = null;
    this.renderControls();
  }

  setGroup(id: string): void {
    this.group = CHART_GROUPS.find((g) => g.id === id) ?? CHART_GROUPS[0];
    this.signals = graphableSignals(this.dbc, this.group);
    this.renderControls();
    this.renderChips();
    this.rerender();
  }

  render(clock: ChartClock): void {
    this.lastClock = clock;
    const [t0, t1] = this.range(clock);
    this.lastRange = [t0, t1];
    const sel = this.selected.get(this.group.id)!;
    const shown = this.signals.filter((s) => sel.has(s.key));

    if (!shown.length) {
      this.panels.innerHTML = `<p class="empty chart-empty">Pick a signal above to plot it.</p>`;
      this.axis.replaceChildren();
      return;
    }

    const plotW = Math.max(120, this.panels.clientWidth - LABEL_W - 8);
    const refT = clock.kind === "trace" ? clock.cursorS : t1;
    const cursorX =
      clock.kind === "trace" && clock.cursorS >= t0 && clock.cursorS <= t1
        ? xOf(clock.cursorS, t0, t1, plotW)
        : null;
    const hoverX = this.hoverT === null ? null : xOf(this.hoverT, t0, t1, plotW);

    this.panels.innerHTML = shown
      .map((s) => {
        const hist = this.history.get(s.key);
        const p = buildPanel(hist, t0, t1, plotW, PANEL_H, refT);
        const atT = this.hoverT ?? refT;
        const shownValue = hist?.valueAt(Math.min(atT, t1), t0) ?? null;
        const when =
          this.hoverT === null ? "" : ` <span class="muted">at ${this.timeLabel(this.hoverT, clock)}</span>`;
        const valueText =
          shownValue === null ? "–" : `${formatValue(shownValue)}${s.unit ? ` ${s.unit}` : ""}`;
        const range =
          p.min === null
            ? ""
            : `<span class="muted panel-range">range ${formatValue(p.min)} – ${formatValue(p.max!)}</span>`;

        let body: string;
        if (p.empty) {
          body = `<text class="c-empty" x="${LABEL_W + plotW / 2}" y="${PAD_Y + PANEL_H / 2}" text-anchor="middle">No samples in this window</text>`;
        } else {
          const grid = p.ticks
            .map(
              (t) =>
                `<line class="c-grid" x1="${LABEL_W}" x2="${LABEL_W + plotW}" y1="${t.y}" y2="${t.y}"/>` +
                `<text class="c-tick" x="${LABEL_W - 6}" y="${t.y + 4}" text-anchor="end">${t.label}</text>`,
            )
            .join("");
          let hoverMark = "";
          if (hoverX !== null && shownValue !== null) {
            const hy = ((p.hi - shownValue) / (p.hi - p.lo)) * PANEL_H;
            hoverMark = `<circle class="c-dot" cx="${LABEL_W + hoverX}" cy="${hy}" r="4"/>`;
          }
          body =
            `<g transform="translate(0 ${PAD_Y})">${grid}` +
            `<g transform="translate(${LABEL_W} 0)"><path class="c-band" d="${p.band}"/><path class="c-line" d="${p.line}"/></g>` +
            (cursorX !== null ? vline("c-cursor", LABEL_W + cursorX) : "") +
            (hoverX !== null ? vline("c-hover", LABEL_W + hoverX) : "") +
            hoverMark +
            `</g>`;
        }
        return (
          `<div class="panel"><div class="panel-head">` +
          `<span class="panel-key" aria-hidden="true"></span>` +
          `<span class="panel-title">${s.signal}</span><span class="muted panel-msg">${s.message}</span>` +
          `${range}<span class="panel-value">${valueText}${when}</span></div>` +
          `<svg class="panel-svg" width="${LABEL_W + plotW}" height="${PANEL_H + PAD_Y * 2}" ` +
          `role="img" aria-label="${s.signal} over ${this.windowLabel()}">${body}</svg></div>`
        );
      })
      .join("");

    const ticks = timeTicks(t0, t1)
      .map((t, i, all) => {
        const x = LABEL_W + xOf(t, t0, t1, plotW);
        const anchor = i === 0 ? "start" : i === all.length - 1 ? "end" : "middle";
        return `<text class="c-tick" x="${x}" y="14" text-anchor="${anchor}">${this.timeLabel(t, clock)}</text>`;
      })
      .join("");
    this.axis.innerHTML = `<svg width="${LABEL_W + plotW}" height="20">${ticks}</svg>`;
  }

  private rerender(): void {
    if (this.lastClock) this.render(this.lastClock);
  }

  private range(clock: ChartClock): [number, number] {
    if (clock.kind === "live") {
      const w = this.windowS === "all" ? 60 : this.windowS;
      return [clock.nowS - w, clock.nowS];
    }
    const span = Math.max(clock.endS - clock.startS, 1e-3);
    const w = this.windowS === "all" ? span : this.windowS;
    return traceChartRange(w, clock.startS, clock.endS, clock.cursorS);
  }

  private timeAt(e: PointerEvent | MouseEvent): number | null {
    const svg = (e.target as Element).closest?.("svg");
    if (!svg) return null;
    const x = e.clientX - svg.getBoundingClientRect().left - LABEL_W;
    const plotW = svg.width.baseVal.value - LABEL_W;
    if (x < 0 || x > plotW) return null;
    const [t0, t1] = this.lastRange;
    return t0 + (x / plotW) * (t1 - t0);
  }

  private timeLabel(t: number, clock: ChartClock): string {
    if (clock.kind === "trace") return formatClock(t - clock.startS);
    const ago = clock.nowS - t;
    return ago < 0.5 ? "now" : `−${formatClock(ago)}`;
  }

  private windowLabel(): string {
    return this.windowS === "all" ? "the whole trace" : `the last ${formatWindow(this.windowS)}`;
  }

  private renderControls(): void {
    const groupBtns = CHART_GROUPS.map(
      (g) =>
        `<button data-group="${g.id}" aria-pressed="${g.id === this.group.id}">${g.label}</button>`,
    ).join("");
    const trace = this.lastClock?.kind === "trace" || this.windowS === "all";
    const winBtns = [
      ...(trace ? [`<button data-window="all" aria-pressed="${this.windowS === "all"}">All</button>`] : []),
      ...WINDOWS_S.map(
        (s) => `<button data-window="${s}" aria-pressed="${this.windowS === s}">${formatWindow(s)}</button>`,
      ),
    ].join("");
    this.controls.innerHTML =
      `<div class="seg" role="group" aria-label="Chart group">${groupBtns}</div>` +
      `<div class="seg" role="group" aria-label="Time window">${winBtns}</div>`;
    this.controls.querySelectorAll<HTMLButtonElement>("[data-group]").forEach((b) =>
      b.addEventListener("click", () => this.setGroup(b.dataset.group!)),
    );
    this.controls.querySelectorAll<HTMLButtonElement>("[data-window]").forEach((b) =>
      b.addEventListener("click", () => {
        const w = b.dataset.window!;
        this.windowS = w === "all" ? "all" : Number(w);
        this.renderControls();
        this.rerender();
      }),
    );
  }

  private renderChips(): void {
    const sel = this.selected.get(this.group.id)!;
    const byMsg = new Map<string, ChartSignal[]>();
    for (const s of this.signals) {
      if (!byMsg.has(s.message)) byMsg.set(s.message, []);
      byMsg.get(s.message)!.push(s);
    }
    this.chips.innerHTML = [...byMsg]
      .map(
        ([msg, sigs]) =>
          `<div class="chip-row"><span class="chip-label">${msg}</span>` +
          sigs
            .map(
              (s) =>
                `<button class="chip" data-key="${s.key}" aria-pressed="${sel.has(s.key)}">${s.signal}</button>`,
            )
            .join("") +
          `</div>`,
      )
      .join("");
    this.chips.querySelectorAll<HTMLButtonElement>(".chip").forEach((b) =>
      b.addEventListener("click", () => {
        const key = b.dataset.key!;
        if (sel.has(key)) sel.delete(key);
        else sel.add(key);
        b.setAttribute("aria-pressed", String(sel.has(key)));
        this.rerender();
      }),
    );
  }
}

function xOf(t: number, t0: number, t1: number, w: number): number {
  return ((t - t0) / (t1 - t0)) * w;
}

function vline(cls: string, x: number): string {
  return `<line class="${cls}" x1="${x}" x2="${x}" y1="0" y2="${PANEL_H}"/>`;
}
