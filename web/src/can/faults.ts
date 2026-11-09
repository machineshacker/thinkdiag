/**
 * Fault/warning interpretation, ported from think_diag.can.
 * Which signals are fault/warning candidates is decided at export time
 * (tools/export_dbc.py) by the Python functions; only the value checks
 * live here.
 */

import type { SignalValue } from "./dbc";

/**
 * Labels on fault signals that contain a fault keyword but mean "all clear".
 * These are every such label in ThinkCAN.dbc (see faults.test.ts).
 */
const FAULT_BENIGN = new Set([
  "no error",
  "error not present",
  "fault not present",
  "less than 10% failed cells",
]);

/**
 * Port of is_signal_faulted, plus the benign-label exclusion above.
 *
 * In the TUI, cantools hands choice labels over as NamedSignalValue, which
 * is neither str nor number, so is_signal_faulted never flags a labelled
 * value.  Here labels arrive as strings, and a bare keyword match would
 * flag "No error" and "Error not present" as faults.
 */
export function isSignalFaulted(value: SignalValue): boolean {
  if (typeof value === "string") {
    const v = value.toLowerCase();
    if (FAULT_BENIGN.has(v)) return false;
    return ["error", "fault", "failed", "shutdown"].some((kw) => v.includes(kw));
  }
  return value !== 0;
}

/**
 * A warning label must name a problem.  Word boundaries matter: a bare
 * "low" matched "Light Flashing Slow" and "Power allowed to PAS".
 * Charge-scheduling states ("Waiting driver") and lamp states ("Light On")
 * are not problems, so they don't match.
 */
const WARNING_LABEL =
  /\b(error|fault|failed|failure|shutdown|overtemp|overcurrent|overvoltage|warning|missing|deflation|interrupt charging|delayed|shorted|open line|limphome|low)\b/i;

/** Labels that match WARNING_LABEL but mean "all clear". */
const WARNING_BENIGN = new Set([
  "no error",
  "no problem",
  "error not present",
  "fault not present",
  "less than 10% failed cells",
  "do not interrupt charging",
  "no delay in charge",
  "no delay in discharge",
]);

/**
 * Whether a warning-candidate signal is reporting a problem.
 *
 * Only a choice label that names a problem counts: "Error present", "Fast
 * deflation", "Very Low (RED)".  Everything else is suppressed, including
 * normal states ("Light On", "Drive"), all-clear labels ("Error not
 * present"), and raw numbers with no label, which say nothing about an
 * error.
 *
 * The TUI's is_warning_active never flags a labelled value (cantools'
 * NamedSignalValue is neither str nor number), so its warnings list is
 * always empty; this is the rule it was meant to apply.
 */
export function isWarningActive(value: SignalValue): boolean {
  if (typeof value !== "string") return false;
  const v = value.trim().toLowerCase();
  return !WARNING_BENIGN.has(v) && WARNING_LABEL.test(v);
}
