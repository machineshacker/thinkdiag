import type { SignalValue } from "./dbc";

/**
 * Port of tui.format_value: integral numbers print without a decimal,
 * everything else like Python's f"{value:.4g}".
 */
export function formatValue(value: SignalValue): string {
  if (typeof value === "string") return value;
  if (Number.isInteger(value)) return String(value);
  return formatG(value, 4);
}

/** Python's "%.{p}g": shortest of fixed/exponent, trailing zeros stripped. */
export function formatG(value: number, precision: number): string {
  if (!Number.isFinite(value)) return value > 0 ? "inf" : value < 0 ? "-inf" : "nan";
  if (value === 0) return "0";
  const exp = Math.floor(Math.log10(Math.abs(Number(value.toPrecision(precision)))));
  if (exp < -4 || exp >= precision) {
    const [mant, e] = value.toExponential(precision - 1).split("e");
    const sign = e.startsWith("-") ? "-" : "+";
    const digits = e.replace(/^[+-]/, "").padStart(2, "0");
    return `${stripZeros(mant)}e${sign}${digits}`;
  }
  return stripZeros(value.toFixed(Math.max(0, precision - 1 - exp)));
}

function stripZeros(s: string): string {
  return s.includes(".") ? s.replace(/\.?0+$/, "") : s;
}

export function hexId(id: number): string {
  return "0x" + id.toString(16).toUpperCase().padStart(3, "0");
}

export function hexBytes(data: Uint8Array): string {
  return Array.from(data, (b) => b.toString(16).toUpperCase().padStart(2, "0")).join(" ");
}
