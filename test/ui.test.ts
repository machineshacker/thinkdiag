// @vitest-environment happy-dom
/**
 * Smoke test of the real page: loads index.html's body and main.ts, opens
 * a trace through the file input, and checks the table, alerts and
 * playback controls respond.  Web Serial is absent here, which also
 * exercises the "unsupported browser" path.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { beforeAll, describe, expect, it, vi } from "vitest";

const html = readFileSync(join(__dirname, "../index.html"), "utf8");
const TRACE = "think-diag-20261202-140652-CDCM-reset-noHV.trc";
const trace = readFileSync(join(__dirname, "../trc", TRACE), "utf8");

const $ = <T extends HTMLElement = HTMLElement>(id: string) =>
  document.getElementById(id) as T;

/** Let the rAF-driven render loop run a few UI intervals. */
async function settle(ms = 300): Promise<void> {
  await new Promise((r) => setTimeout(r, ms));
}

describe("web UI", () => {
  beforeAll(async () => {
    // Drop the module <script>; main.ts is imported directly below.
    document.body.innerHTML = html
      .match(/<body>([\s\S]*)<\/body>/)![1]
      .replace(/<script[\s\S]*?<\/script>/g, "");
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) =>
      setTimeout(() => cb(performance.now()), 16),
    );
    await import("../src/main");
  });

  it("flags missing Web Serial and disables Connect", () => {
    expect($("unsupported").hidden).toBe(false);
    expect($<HTMLButtonElement>("connect").disabled).toBe(true);
  });

  it("loads a trace from the file input", async () => {
    const input = $<HTMLInputElement>("trace-file");
    const file = new File([trace], TRACE);
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    input.dispatchEvent(new Event("change"));
    await settle();

    expect($("playback").hidden).toBe(false);
    expect($("status").dataset.state).toBe("trace");
    expect($("status").textContent).toContain(TRACE);
    // At t=0 only the first timestamp's frames have been applied.
    expect($("signal-rows").querySelectorAll("tr.msg").length).toBeGreaterThan(0);
    expect($("no-data").hidden).toBe(true);
  });

  it("seeking fills the table and keeps message rows sorted by ID", async () => {
    const seek = $<HTMLInputElement>("seek");
    seek.value = "1000";
    seek.dispatchEvent(new Event("input"));
    await settle();
    expect($("signal-rows").querySelectorAll("tr.msg").length).toBeGreaterThan(5);
    const ids = [...$("signal-rows").querySelectorAll("tr.msg td.id")].map((td) =>
      parseInt(td.textContent!, 16),
    );
    expect(ids).toEqual([...ids].sort((a, b) => a - b));
  });

  it("shows recorded history faults in their own sidebar section", () => {
    // The seek test above left playback at the end of the trace.
    const items = [...$("history").querySelectorAll("li:not(.empty):not(.group)")];
    expect(items.length).toBeGreaterThan(0);
    expect($("history-count").textContent).toBe(String(items.length));
    // Grouped under a sub-heading per source; prefix dropped in the list.
    expect([...$("history").querySelectorAll("li.group")].map((g) => g.textContent)).toContain(
      "BMS fault history",
    );
    expect(items.some((li) => li.textContent!.includes("History_Flt_"))).toBe(false);
    expect($("faults").textContent).not.toContain("0x723");
  });

  it("has a latched faults section kept apart from live faults", () => {
    const items = [...$("latched").querySelectorAll("li:not(.empty)")];
    expect($("latched-count").textContent).toBe(String(items.length));
    expect(items.every((li) => /^0x722 /.test(li.textContent!))).toBe(true);
    expect(items.some((li) => li.textContent!.includes("Latched_Flt_"))).toBe(false);
    expect($("faults").textContent).not.toContain("0x722");
  });

  it("blinks the fault status rail button for the PTC-latched car", () => {
    // The trace ends with contactor code 43 and the CDCM latch set.
    const tab = $("tab-faults");
    expect(tab.classList.contains("fault-mode")).toBe(true);
    expect($("fault-mode-label").textContent).toBe("Fault mode");
    tab.click();
    expect($("view-faults").hidden).toBe(false);
  });

  it("shows the fault view with resets disabled during trace playback", async () => {
    await new Promise((r) => setTimeout(r, 250));
    expect(document.querySelector<HTMLElement>(".fs-banner")!.dataset.mode).toBe("fault");
    expect(document.querySelector<HTMLButtonElement>("#bms-reset")!.disabled).toBe(true);
    expect(document.querySelector(".fs-bms-gate")!.textContent).toMatch(/Trace playback/);
    expect(document.querySelector(".fs-reasons")!.textContent).toContain("PTCHVMissing");
    $("tab-signals").click();
  });

  it("filters rows by signal name", () => {
    const firstSig = $("signal-rows").querySelector("tr.sig td:nth-child(2)")!.textContent!;
    const filter = $<HTMLInputElement>("filter");
    filter.value = firstSig;
    filter.dispatchEvent(new Event("input"));
    const visible = [...$("signal-rows").querySelectorAll("tr.sig")].filter(
      (r) => !(r as HTMLElement).hidden,
    );
    expect(visible.length).toBeGreaterThan(0);
    expect(visible.every((r) => r.textContent!.toLowerCase().includes(firstSig.toLowerCase()))).toBe(
      true,
    );
    filter.value = "";
    filter.dispatchEvent(new Event("input"));
  });

  it("narrows the table with the system and message buttons", async () => {
    const visibleIds = () =>
      [...$("signal-rows").querySelectorAll<HTMLElement>("tr.msg")]
        .filter((r) => !r.hidden)
        .map((r) => r.querySelector("td.id")!.textContent!);
    const all = visibleIds();
    const sys = (name: string) =>
      [...document.querySelectorAll<HTMLButtonElement>(".mf-sys")].find((b) =>
        b.textContent!.startsWith(name),
      )!;
    sys("BMS").click();
    const bms = visibleIds();
    expect(bms.length).toBeGreaterThan(0);
    expect(bms.length).toBeLessThan(all.length);
    expect(bms).toContain("0x301");
    expect(bms).not.toContain("0x202"); // PCU

    // One message within BMS
    document.querySelector<HTMLButtonElement>('.mf-msg[data-id="769"]')!.click();
    expect(visibleIds()).toEqual(["0x301"]);

    // Text filter combines with the buttons
    const filter = $<HTMLInputElement>("filter");
    filter.value = "no-such-signal";
    filter.dispatchEvent(new Event("input"));
    expect(visibleIds()).toEqual([]);
    filter.value = "";
    filter.dispatchEvent(new Event("input"));

    sys("All").click();
    expect(visibleIds()).toEqual(all);
  });

  it("plays and advances the clock and raw log", async () => {
    const seek = $<HTMLInputElement>("seek");
    seek.value = "0";
    seek.dispatchEvent(new Event("input"));
    $<HTMLSelectElement>("speed").value = "8";
    $("speed").dispatchEvent(new Event("change"));
    $("play").click();
    await settle(400);
    expect($("play").getAttribute("aria-label")).toBe("Pause");
    expect($("clock").textContent).not.toMatch(/^0\.0 /);
    expect($("raw").textContent!.length).toBeGreaterThan(0);
    $("play").click();
  });

  it("closes the trace and clears the table", async () => {
    $("close-trace").click();
    await settle();
    expect($("playback").hidden).toBe(true);
    expect($("signal-rows").children.length).toBe(0);
    expect($("no-data").hidden).toBe(false);
  });
});
