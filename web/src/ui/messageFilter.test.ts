// @vitest-environment happy-dom
import { describe, expect, it, vi } from "vitest";
import { Dbc, type DbcJson } from "../can/dbc";
import dbcJson from "../generated/thinkcan.json";
import { groupBySystem, MessageFilter, messageLabel, OTHER, systemOf } from "./messageFilter";

const dbc = new Dbc(dbcJson as DbcJson);

describe("systemOf / groupBySystem", () => {
  it("groups by DBC sender", () => {
    expect(systemOf(dbc, 0x301)).toBe("BMS");
    expect(systemOf(dbc, 0x610)).toBe("BMS"); // EDL_Data00 is sent by the BMS
    expect(systemOf(dbc, 0x250)).toBe("VCU");
    expect(systemOf(dbc, 0x202)).toBe("PCU");
  });

  it("puts reserved, senderless and unknown frames under OTHER", () => {
    expect(systemOf(dbc, 0x359)).toBe(OTHER); // Reserved_392
    expect(systemOf(dbc, 0x33)).toBe(OTHER); // CCP_VCU_DTO, no sender
    expect(systemOf(dbc, 0x7fe)).toBe(OTHER); // not in the DBC
  });

  it("orders systems like the TUI sidebar, OTHER last, IDs ascending", () => {
    const g = groupBySystem(dbc, [0x7fe, 0x250, 0x408, 0x301, 0x202, 0x300]);
    expect([...g.keys()]).toEqual(["BMS", "PCU", "VCU", "CDCM", OTHER]);
    expect(g.get("BMS")).toEqual([0x300, 0x301]);
  });

  it("labels by hex or name", () => {
    expect(messageLabel(dbc, 0x250, "hex")).toBe("0x250");
    expect(messageLabel(dbc, 0x250, "name")).toBe("VCU_Immo");
    expect(messageLabel(dbc, 0x7fe, "name")).toBe("0x7FE"); // unknown: hex either way
  });
});

describe("MessageFilter", () => {
  const ids = [0x300, 0x301, 0x302, 0x202, 0x250, 0x440];
  const setup = () => {
    const root = document.createElement("div");
    const mf = new MessageFilter(root, dbc);
    mf.update(ids);
    const onChange = vi.fn();
    mf.onChange = onChange;
    const sys = (name: string) =>
      [...root.querySelectorAll<HTMLButtonElement>(".mf-sys")].find((b) =>
        b.textContent!.startsWith(name),
      )!;
    return { root, mf, onChange, sys };
  };

  it("shows ALL plus one button per system with counts", () => {
    const { root } = setup();
    const labels = [...root.querySelectorAll(".mf-sys")].map((b) => b.textContent);
    expect(labels).toEqual(["All6", "BMS3", "PCU1", "VCU2"]);
    expect(root.querySelector(".mf-messages")!.hasAttribute("hidden")).toBe(true);
  });

  it("selecting a system filters to it and reveals its messages", () => {
    const { root, mf, onChange, sys } = setup();
    sys("BMS").click();
    expect(onChange).toHaveBeenCalled();
    expect(ids.filter((id) => mf.matches(id))).toEqual([0x300, 0x301, 0x302]);
    const msgs = [...root.querySelectorAll(".mf-msg")].map((b) => b.textContent);
    expect(msgs).toEqual(["0x300", "0x301", "0x302"]);
    expect(sys("BMS").getAttribute("aria-pressed")).toBe("true");
  });

  it("message toggles narrow within the system; none on = whole system", () => {
    const { root, mf, sys } = setup();
    sys("BMS").click();
    const btn = (label: string) =>
      [...root.querySelectorAll<HTMLButtonElement>(".mf-msg")].find((b) => b.textContent === label)!;
    btn("0x301").click();
    btn("0x302").click();
    expect(ids.filter((id) => mf.matches(id))).toEqual([0x301, 0x302]);
    btn("0x301").click();
    btn("0x302").click();
    expect(ids.filter((id) => mf.matches(id))).toEqual([0x300, 0x301, 0x302]);
  });

  it("switches message labels between hex and name, with the other in the tooltip", () => {
    const { root, sys } = setup();
    sys("VCU").click();
    const name = root.querySelector<HTMLButtonElement>('.mf-mode [data-mode="name"]')!;
    name.click();
    expect(name.getAttribute("aria-pressed")).toBe("true");
    const first = root.querySelector(".mf-msg")!;
    expect(first.textContent).toBe("VCU_Immo");
    expect(first.getAttribute("title")).toBe("0x250");
  });

  it("ALL clears the selection", () => {
    const { mf, sys } = setup();
    sys("PCU").click();
    sys("All").click();
    expect(ids.every((id) => mf.matches(id))).toBe(true);
  });

  it("resets when the selected system's traffic goes away", () => {
    const { mf, sys } = setup();
    sys("VCU").click();
    mf.update([0x300]);
    expect(mf.system).toBeNull();
  });
});
