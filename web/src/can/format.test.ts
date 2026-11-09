import { describe, expect, it } from "vitest";
import { isSignalFaulted, isWarningActive } from "./faults";
import { formatG, formatValue, hexBytes, hexId } from "./format";

describe("formatValue (port of tui.format_value)", () => {
  it.each([
    [12, "12"],
    [12.0, "12"],
    [-3, "-3"],
    [3.14159, "3.142"],
    [0.5, "0.5"],
    [123.456, "123.5"],
    [12345.6, "1.235e+04"],
    [0.00001234, "1.234e-05"],
    [0.0001, "0.0001"],
    ["Error present", "Error present"],
  ])("%s → %s", (v, want) => expect(formatValue(v)).toBe(want));

  it("formatG rounds the way %g does at the exponent boundary", () => {
    expect(formatG(9999.5, 4)).toBe("1e+04");
    expect(formatG(999.95, 4)).toBe("1000");
  });
});

describe("hex helpers", () => {
  it("formats IDs and bytes", () => {
    expect(hexId(0x61e)).toBe("0x61E");
    expect(hexId(0x10)).toBe("0x010");
    expect(hexBytes(Uint8Array.from([0, 0xab, 5]))).toBe("00 AB 05");
  });
});

describe("faults (ports of is_signal_faulted / is_warning_active)", () => {
  it("treats non-zero numbers and fault labels as faults", () => {
    expect(isSignalFaulted(0)).toBe(false);
    expect(isSignalFaulted(1)).toBe(true);
    expect(isSignalFaulted("Error present")).toBe(true);
    expect(isSignalFaulted("Shutdown requested")).toBe(true);
    expect(isSignalFaulted("Normal")).toBe(false);
  });

  it("treats benign labels as inactive warnings", () => {
    expect(isWarningActive("No error")).toBe(false);
    expect(isWarningActive("Fault not present")).toBe(false);
    expect(isWarningActive("Overtemp")).toBe(true);
    expect(isWarningActive(0)).toBe(false);
  });
});

describe("fault labels in ThinkCAN.dbc", () => {
  it("flags every fault-keyword label except the all-clear ones", async () => {
    const dbcJson = (await import("../generated/thinkcan.json")).default as {
      messages: { id: number; signals: { name: string; choices: Record<string, string> | null }[] }[];
      faultSignals: Record<string, string[]>;
    };
    const byId = new Map(dbcJson.messages.map((m) => [m.id, m]));
    const flagged = new Set<string>();
    const clear = new Set<string>();
    for (const [id, names] of Object.entries(dbcJson.faultSignals)) {
      for (const n of names) {
        const sig = byId.get(Number(id))!.signals.find((s) => s.name === n)!;
        for (const label of Object.values(sig.choices ?? {})) {
          if (!/error|fault|failed|shutdown/i.test(label)) continue;
          (isSignalFaulted(label) ? flagged : clear).add(label);
        }
      }
    }
    expect([...clear].sort()).toEqual([
      "Error not present",
      "Fault not present",
      "Less than 10% failed cells",
      "No error",
    ]);
    expect(flagged).toContain("Error present");
    expect(flagged).toContain("More than 10% failed cells");
    expect(flagged).toContain("General error active");
  });
});

describe("warning labels in ThinkCAN.dbc", () => {
  it("warns only on labels that name a problem", async () => {
    const dbcJson = (await import("../generated/thinkcan.json")).default as {
      messages: { id: number; signals: { name: string; choices: Record<string, string> | null }[] }[];
      warningSignals: Record<string, string[]>;
    };
    const byId = new Map(dbcJson.messages.map((m) => [m.id, m]));
    const active = new Set<string>();
    for (const [id, names] of Object.entries(dbcJson.warningSignals)) {
      for (const n of names) {
        const sig = byId.get(Number(id))!.signals.find((s) => s.name === n)!;
        for (const label of Object.values(sig.choices ?? {})) {
          if (isWarningActive(label)) active.add(label.trim());
        }
      }
    }
    // The full list, so any change to the rule shows up as a diff here.
    expect([...active].sort()).toEqual([
      "ABS error",
      "BMS critical overtemp fault reached. Immediate shutdown",
      "BMS overtemp level 1 reached.",
      "BMS overtemp level 2 reached.",
      "Battery pack critical overtemp reached. Immediate shutdown",
      "Battery pack overtemp warning level 1 reached. Introducing LOS",
      "Battery pack overtemp warning level 2 reached.",
      "Blinking 2Hz Error",
      "Category delayed switch-off",
      "Charge delayed until correct Temp",
      "Discharge delayed until correct Temp",
      "EBD error",
      "ESP error",
      "ESP system error",
      "Error",
      "Error in PAS.",
      "Error ocurred",
      "Error present",
      "External HV iso error detected",
      "Fast deflation",
      "Fault",
      "Fault present",
      "Flashing fault code",
      "General error active",
      "HV Missing",
      "Int. or Ext. ISO fault",
      "Internal HV iso error detected",
      "Interrupt charging",
      "Limphome",
      "Missing sensor",
      "More than 10% failed cells",
      "Non-Recoverable Error",
      "Not inserted or PIN error",
      "Other Failure State",
      "PCU detected an error",
      "Recoverable Error",
      "SAS signal error",
      "Shorted or Open Line",
      "Shutdown",
      "Thermal iso error detected",
      "Very Low (RED)",
    ]);
  });

  it.each([
    "Error not present",
    "Light Flashing Slow",
    "Slow Blink",
    "No power allowed to PAS",
    "Power allowed to PAS",
    "Light On",
    "Off Plug",
    "Waiting driver",
    "Do not interrupt charging",
  ])("suppresses %j", (label) => expect(isWarningActive(label)).toBe(false));

  it("ignores unlabelled raw numbers", () => {
    expect(isWarningActive(3)).toBe(false);
  });
});
