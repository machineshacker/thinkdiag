// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import type { CanFrame } from "../can/trc";
import type { CarFaultState } from "../faults/carStatus";
import { ResetController } from "../faults/resets";
import { ARM_MS, FaultPanel } from "./faultPanel";

const PTC_LATCHED: CarFaultState = {
  haveBms: true,
  contactor: { code: 43, description: "PTC Heater Fault (S)", category: "service" },
  errReason: { code: 5, description: "Current Limit On High Temperature", category: "other" },
  needsBmsReset: true,
  cdcmReasons: ["CDCM_Error: PTCHVMissing latched (EEPROM 0x0A)"],
  faultMode: true,
};
const HEALTHY: CarFaultState = {
  haveBms: true,
  contactor: { code: 0, description: "Conditions OK", category: "ok" },
  errReason: { code: 0, description: "No Error", category: "ok" },
  needsBmsReset: false,
  cdcmReasons: [],
  faultMode: false,
};

function setup() {
  const sent: CanFrame[] = [];
  const resets = new ResetController({
    send: async (f) => void sent.push(f),
    setTimeout: () => 0,
    forget: () => {},
  });
  let now = 1000;
  const root = document.createElement("div");
  const panel = new FaultPanel(root, resets, () => now);
  resets.onChange = () => panel.refresh();
  const q = <T extends HTMLElement>(sel: string) => root.querySelector<T>(sel)!;
  return { root, panel, sent, q, tick: (ms: number) => (now += ms) };
}

describe("FaultPanel", () => {
  it("shows fault mode, codes with categories, and CDCM reasons", () => {
    const { panel, q } = setup();
    panel.update(PTC_LATCHED, "live", []);
    expect(q(".fs-banner").dataset.mode).toBe("fault");
    expect(q(".fs-contactor").textContent).toContain("43");
    expect(q(".fs-contactor").textContent).toContain("Service fault");
    expect(q(".fs-reasons").textContent).toContain("PTCHVMissing");
    expect(q(".fs-bms-hint").textContent).toMatch(/BMS reset/);
  });

  it("needs two presses: the first arms and names the frame, the second sends", () => {
    const { panel, q, sent } = setup();
    panel.update(PTC_LATCHED, "live", []);
    const btn = q<HTMLButtonElement>("#bms-reset");
    expect(btn.disabled).toBe(false);
    btn.click();
    expect(sent).toEqual([]);
    expect(btn.textContent).toBe("Confirm: send 0x61E 04 11 00 00 00 00 00 00");
    btn.click();
    expect(sent.map((f) => f.id)).toEqual([0x61e]);
    expect(btn.disabled).toBe(true); // in flight
    expect(btn.textContent).toBe("Sending reset…");
  });

  it("an armed button expires after ARM_MS", () => {
    const { panel, q, sent, tick } = setup();
    panel.update(PTC_LATCHED, "live", []);
    const btn = q<HTMLButtonElement>("#cdcm-reset");
    btn.click();
    tick(ARM_MS + 1);
    btn.click(); // arms again rather than sending
    expect(sent).toEqual([]);
    expect(btn.classList.contains("armed")).toBe(true);
  });

  it("CDCM reset sends 0x776 first", () => {
    const { panel, q, sent } = setup();
    panel.update(PTC_LATCHED, "live", []);
    const btn = q<HTMLButtonElement>("#cdcm-reset");
    btn.click();
    btn.click();
    expect(sent.map((f) => f.id)).toEqual([0x776]);
    expect(btn.textContent).toBe("Clearing CDCM latch…");
  });

  it.each([
    ["trace", /Trace playback/],
    ["offline", /Connect an adapter/],
  ] as const)("disables resets when %s", (link, reason) => {
    const { panel, q } = setup();
    panel.update(PTC_LATCHED, link, []);
    expect(q<HTMLButtonElement>("#bms-reset").disabled).toBe(true);
    expect(q<HTMLButtonElement>("#cdcm-reset").disabled).toBe(true);
    expect(q(".fs-bms-gate").textContent).toMatch(reason);
  });

  it("keeps resets disabled on a healthy car, as the TUI hides them", () => {
    const { panel, q } = setup();
    panel.update(HEALTHY, "live", []);
    expect(q(".fs-banner").dataset.mode).toBe("ok");
    expect(q<HTMLButtonElement>("#bms-reset").disabled).toBe(true);
    expect(q(".fs-bms-gate").textContent).toMatch(/isn't needed/);
    expect(q<HTMLButtonElement>("#cdcm-reset").disabled).toBe(true);
  });

  it("lists related faults", () => {
    const { panel, q } = setup();
    panel.update(PTC_LATCHED, "live", [
      { id: 0x409, message: "CDCM_Error", signal: "PTCHVMissing", value: 1 },
    ]);
    expect(q(".fs-rel-count").textContent).toBe("1");
    expect(q(".fs-rel-list").textContent).toContain("0x409 PTCHVMissing");
  });
});
