/**
 * Signals left out of the faults and warnings lists (and the table's fault
 * highlighting).  They stay decoded and visible in the signal table.
 */

export interface IgnoredSignal {
  frameId: number;
  /** Exact signal name, or a pattern for a family of fields. */
  signal: string | RegExp;
  reason: string;
}

const NO_FRONT_DEMIST = "Front demist isn't fitted to North American cars";
const NOT_A_FAULT = "Identifier field, not a fault state";

export const IGNORED_ALERT_SIGNALS: IgnoredSignal[] = [
  { frameId: 0x409, signal: "FrontDemist1OC", reason: NO_FRONT_DEMIST },
  { frameId: 0x409, signal: "FrontDemist1SC", reason: NO_FRONT_DEMIST },
  { frameId: 0x409, signal: "FrontDemist2OC", reason: NO_FRONT_DEMIST },
  { frameId: 0x409, signal: "FrontDemist2SC", reason: NO_FRONT_DEMIST },
  // RectifierID_1..3 on the charger frames 0x353–0x355.
  { frameId: 0x353, signal: /^RectifierID_\d+$/, reason: NOT_A_FAULT },
  { frameId: 0x354, signal: /^RectifierID_\d+$/, reason: NOT_A_FAULT },
  { frameId: 0x355, signal: /^RectifierID_\d+$/, reason: NOT_A_FAULT },
];

export function isIgnoredAlert(
  frameId: number,
  signal: string,
  ignored: IgnoredSignal[] = IGNORED_ALERT_SIGNALS,
): boolean {
  return ignored.some(
    (i) =>
      i.frameId === frameId &&
      (typeof i.signal === "string" ? i.signal === signal : i.signal.test(signal)),
  );
}
