/**
 * Half-circle analog gauges in SVG, one card per PERFORMANCE_GAUGES entry.
 * The arc is tinted by zone, a band and needle mark the value, and status
 * (warning / critical / out of range / no data) is spelled out in text so
 * it never rides on colour alone.
 */

import { gaugeModel, gaugeZoneLevel, type GaugeConfig, type GaugeModel } from "../dashboard/config";

const CX = 100;
const CY = 100;
const R = 80;

/** Point on the arc: frac 0 = left end, 1 = right end; r is relative to R. */
function pt(frac: number, r: number): [number, number] {
  const a = Math.PI * frac;
  return [round(CX - R * r * Math.cos(a)), round(CY - R * r * Math.sin(a))];
}

function arc(f0: number, f1: number, r = 1): string {
  const [x0, y0] = pt(f0, r);
  const [x1, y1] = pt(f1, r);
  return `M${x0},${y0}A${R * r},${R * r} 0 0 1 ${x1},${y1}`;
}

/** Contiguous [f0, f1, level] runs along the scale, sampled like the TUI arc. */
export function zoneRuns(cfg: GaugeConfig, samples = 240): [number, number, string][] {
  const runs: [number, number, string][] = [];
  for (let i = 0; i < samples; i++) {
    const f0 = i / samples;
    const f1 = (i + 1) / samples;
    const v = cfg.vmin + ((f0 + f1) / 2) * (cfg.vmax - cfg.vmin);
    const lvl = gaugeZoneLevel(v, cfg.zones) ?? "none";
    const lastRun = runs[runs.length - 1];
    if (lastRun && lastRun[2] === lvl) lastRun[1] = f1;
    else runs.push([f0, f1, lvl]);
  }
  return runs;
}

function tickLabel(v: number): string {
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

export function statusText(m: GaugeModel): { cls: string; text: string } | null {
  if (m.stale) return { cls: "stale", text: `No data ${Math.floor(m.ageS ?? 0)}s` };
  if (m.value === null) return null;
  const range = m.outOfRange === "below" ? " · below scale" : m.outOfRange === "above" ? " · above scale" : "";
  if (m.level === "crit") return { cls: "crit", text: `▲ Critical${range}` };
  if (m.level === "warn") return { cls: "warn", text: `▲ Warning${range}` };
  return null;
}

function staticSvg(cfg: GaugeConfig): string {
  const zones = zoneRuns(cfg)
    .map(([f0, f1, lvl]) => `<path class="g-zone g-zone-${lvl}" d="${arc(f0, f1)}"/>`)
    .join("");
  const ticks: string[] = [];
  for (let i = 0; i < 5; i++) {
    const f = i / 4;
    const [x0, y0] = pt(f, 0.86);
    const [x1, y1] = pt(f, 1.06);
    const [tx, ty] = pt(f, 1.24);
    const anchor = f < 0.3 ? "end" : f > 0.7 ? "start" : "middle";
    ticks.push(
      `<line class="g-tick" x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}"/>` +
        `<text class="g-tick-label" x="${tx}" y="${ty + 4}" text-anchor="${anchor}">` +
        `${tickLabel(cfg.vmin + f * (cfg.vmax - cfg.vmin))}</text>`,
    );
  }
  return (
    `<svg class="gauge-svg" viewBox="-30 -18 260 126" role="img" aria-hidden="true">` +
    `<path class="g-track" d="${arc(0, 1)}"/>${zones}${ticks.join("")}` +
    `<path class="g-progress" d=""/>` +
    `<line class="g-needle" x1="${CX}" y1="${CY}" x2="${CX}" y2="${CY}"/>` +
    `<circle class="g-hub" cx="${CX}" cy="${CY}" r="5"/>` +
    `</svg>`
  );
}

interface Card {
  cfg: GaugeConfig;
  root: HTMLElement;
  progress: SVGPathElement;
  needle: SVGLineElement;
  value: HTMLElement;
  status: HTMLElement;
  secondary: HTMLElement;
  lastKey: string;
}

export type GaugeInput = (cfg: GaugeConfig) => {
  raw: number | null;
  ageS: number | null;
  secondary?: string;
  /** Forces the gauge to 0 with this reason (see GaugeConfig.zeroWhen). */
  zeroReason?: string | null;
};

export class GaugeGrid {
  private cards: Card[];

  constructor(container: HTMLElement, configs: GaugeConfig[]) {
    container.replaceChildren();
    this.cards = configs.map((cfg) => {
      const root = document.createElement("figure");
      root.className = "gauge";
      root.innerHTML =
        `<figcaption class="gauge-label">${cfg.label}</figcaption>` +
        staticSvg(cfg) +
        `<div class="gauge-readout"><span class="gauge-value">–</span>` +
        ` <span class="gauge-unit">${cfg.unit}</span></div>` +
        `<div class="gauge-status"></div><div class="gauge-secondary"></div>`;
      container.append(root);
      return {
        cfg,
        root,
        progress: root.querySelector(".g-progress")!,
        needle: root.querySelector(".g-needle")!,
        value: root.querySelector(".gauge-value")!,
        status: root.querySelector(".gauge-status")!,
        secondary: root.querySelector(".gauge-secondary")!,
        lastKey: "",
      };
    });
  }

  update(input: GaugeInput): GaugeModel[] {
    return this.cards.map((card) => {
      const { raw, ageS, secondary, zeroReason } = input(card.cfg);
      const m = gaugeModel(card.cfg, raw, ageS, secondary, zeroReason ?? null);
      const status = statusText(m);
      const key = `${m.value}|${m.secondary}|${m.level}|${m.stale}|${m.stale ? Math.floor(m.ageS ?? 0) : ""}`;
      if (key === card.lastKey) return m;
      card.lastKey = key;

      card.root.dataset.level = m.stale ? "stale" : (m.level ?? "ok");
      card.root.classList.toggle("no-value", m.value === null);
      if (m.frac === null) {
        card.progress.setAttribute("d", "");
        card.needle.setAttribute("x2", String(CX));
        card.needle.setAttribute("y2", String(CY));
      } else {
        card.progress.setAttribute("d", m.frac > 0 ? arc(0, m.frac, 0.78) : "");
        const [nx, ny] = pt(m.frac, 0.84);
        card.needle.setAttribute("x2", String(nx));
        card.needle.setAttribute("y2", String(ny));
      }
      card.value.textContent = m.value === null ? "–" : m.value.toFixed(m.config.decimals);
      card.status.textContent = status?.text ?? "";
      card.status.className = `gauge-status ${status?.cls ?? ""}`;
      card.secondary.textContent = m.secondary;
      card.root.setAttribute(
        "aria-label",
        `${m.config.label}: ${m.value === null ? "no data" : `${card.value.textContent} ${m.config.unit}`}` +
          (status ? `, ${status.text}` : ""),
      );
      return m;
    });
  }
}

function round(v: number): number {
  return Math.round(v * 100) / 100;
}
