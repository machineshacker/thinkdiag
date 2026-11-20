// @vitest-environment happy-dom
/**
 * Gauges and charts tabs against a real charging trace: tab switching,
 * gauge readouts and status after a seek, chart panels per selected signal,
 * group/window switching and chip toggling.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { Dbc, type DbcJson } from "../src/can/dbc";
import { parseTrc } from "../src/can/trc";
import { PERFORMANCE_GAUGES } from "../src/dashboard/config";
import dbcJson from "../src/generated/thinkcan.json";

const html = readFileSync(join(__dirname, "../index.html"), "utf8");
const TRACE = "210906 22.00 charging.trc";
const trace = readFileSync(join(__dirname, "../../doc/trc", TRACE), "utf8");

const $ = <T extends HTMLElement = HTMLElement>(id: string) =>
  document.getElementById(id) as T;
const settle = (ms = 400) => new Promise((r) => setTimeout(r, ms));

async function seekToEnd(): Promise<void> {
  const seek = $<HTMLInputElement>("seek");
  seek.value = "1000";
  seek.dispatchEvent(new Event("input"));
  await settle();
}

describe("dashboard UI", () => {
  beforeAll(async () => {
    document.body.innerHTML = html
      .match(/<body>([\s\S]*)<\/body>/)![1]
      .replace(/<script[\s\S]*?<\/script>/g, "");
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) =>
      setTimeout(() => cb(performance.now()), 16),
    );
    await import("../src/main");
    const input = $<HTMLInputElement>("trace-file");
    Object.defineProperty(input, "files", {
      value: [new File([trace], TRACE)],
      configurable: true,
    });
    input.dispatchEvent(new Event("change"));
    await settle();
  });

  it("switches tabs and keeps one panel visible", () => {
    $("tab-gauges").click();
    expect($("view-gauges").hidden).toBe(false);
    expect($("view-signals").hidden).toBe(true);
    expect($("tab-gauges").getAttribute("aria-selected")).toBe("true");
    expect($("tab-signals").tabIndex).toBe(-1);
  });

  it("supports arrow-key tab navigation", () => {
    $("tab-gauges").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
    expect($("view-charts").hidden).toBe(false);
    $("tab-charts").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft" }));
    expect($("view-gauges").hidden).toBe(false);
  });

  it("renders one gauge per config, with readouts matching the decoder", async () => {
    await seekToEnd();
    const cards = [...$("gauges").querySelectorAll<HTMLElement>(".gauge")];
    expect(cards).toHaveLength(PERFORMANCE_GAUGES.length);

    // Expected pack voltage = last 0x301 frame of the trace.
    const dbc = new Dbc(dbcJson as DbcJson);
    const last301 = parseTrc(trace).filter((f) => f.id === 0x301).at(-1)!;
    const volts = dbc.decode(0x301, last301.data)!.signals.sys_voltage as number;
    expect(cards.map((c) => c.querySelector(".gauge-label")!.textContent)).toEqual(
      PERFORMANCE_GAUGES.map((g) => g.label),
    );
    const voltage = cards.find((c) => c.querySelector(".gauge-label")!.textContent === "Pack voltage")!;
    expect(voltage.querySelector(".gauge-value")!.textContent).toBe(volts.toFixed(1));
    expect(voltage.getAttribute("aria-label")).toContain(`${volts.toFixed(1)} V`);
    // Needle moved off the hub.
    const needle = voltage.querySelector(".g-needle")!;
    expect(needle.getAttribute("x2")).not.toBe("100");
  });

  it("states zone status in text, not colour alone", () => {
    for (const card of $("gauges").querySelectorAll<HTMLElement>(".gauge")) {
      const level = card.dataset.level;
      const status = card.querySelector(".gauge-status")!.textContent!;
      if (level === "warn") expect(status).toMatch(/Warning/);
      if (level === "crit") expect(status).toMatch(/Critical/);
      if (level === "ok") expect(status).toBe("");
    }
  });

  it("draws a panel per default signal in the charts tab", async () => {
    $("tab-charts").click();
    await settle();
    const panels = $("charts").querySelectorAll(".panel");
    // Performance panels follow gauge order: current (power reserve), then voltage.
    expect([...panels].map((p) => p.querySelector(".panel-title")!.textContent)).toEqual([
      "sys_current",
      "sys_voltage",
    ]);
    for (const p of panels) {
      expect(p.querySelector(".c-line")!.getAttribute("d")).toMatch(/^M/);
      expect(p.querySelectorAll(".c-tick").length).toBe(5);
    }
    // Trace mode offers the whole-trace window, selected by default.
    expect($("charts").querySelector('[data-window="all"]')!.getAttribute("aria-pressed")).toBe(
      "true",
    );
    expect($("charts").querySelector(".c-cursor")).not.toBeNull();
  });

  it("toggles a signal off and on with its chip", async () => {
    const chip = $("charts").querySelector<HTMLButtonElement>('.chip[data-key="769:sys_current"]')!;
    chip.click();
    await settle(50);
    expect(chip.getAttribute("aria-pressed")).toBe("false");
    expect($("charts").querySelectorAll(".panel")).toHaveLength(1);
    chip.click();
    await settle(50);
    expect($("charts").querySelectorAll(".panel")).toHaveLength(2);
  });

  it("switches group and window", async () => {
    $("charts").querySelector<HTMLButtonElement>('[data-group="charge"]')!.click();
    await settle(50);
    expect($("charts").querySelectorAll(".chip").length).toBeGreaterThan(6);
    expect($("charts").querySelector(".chip-label")!.textContent).toBe("BMS_System_Data_0");

    $("charts").querySelector<HTMLButtonElement>('[data-window="30"]')!.click();
    await settle(300);
    expect($("charts").querySelector('[data-window="30"]')!.getAttribute("aria-pressed")).toBe(
      "true",
    );
    expect($("charts").querySelectorAll(".panel").length).toBeGreaterThan(0);
  });

  it("clears gauges and charts when the trace closes", async () => {
    $("close-trace").click();
    $("tab-gauges").click();
    await settle();
    for (const v of $("gauges").querySelectorAll(".gauge-value")) expect(v.textContent).toBe("–");
  });
});
