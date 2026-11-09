import { HISTORY_FAULT_FRAMES, LATCHED_FAULT_FRAMES } from "./stored";
import { isIgnoredAlert } from "./ignored";

/**
 * DBC decoding against the JSON exported by tools/export_dbc.py.
 *
 * Mirrors cantools' Message.decode(data, decode_choices=True, scaling=True)
 * as used by think_diag.can.decode_message: data shorter than the message
 * length fails (returns null), excess bytes are ignored, and a raw value
 * with a choice label decodes to that label instead of a scaled number.
 */

export interface DbcSignal {
  name: string;
  /** cantools start bit: MSB (sawtooth numbering) for big endian, LSB for little. */
  start: number;
  length: number;
  bigEndian: boolean;
  signed: boolean;
  scale: number;
  offset: number;
  min: number | null;
  max: number | null;
  unit: string;
  choices: Record<string, string> | null;
}

export interface DbcMessage {
  id: number;
  name: string;
  length: number;
  extended: boolean;
  senders: string[];
  signals: DbcSignal[];
}

export interface DbcJson {
  source: string;
  messages: DbcMessage[];
  faultSignals: Record<string, string[]>;
  warningSignals: Record<string, string[]>;
}

export type SignalValue = number | string;

export interface Decoded {
  name: string;
  signals: Record<string, SignalValue>;
}

export class Dbc {
  readonly messages: Map<number, DbcMessage>;
  /** Live fault candidates, minus IGNORED_ALERT_SIGNALS and stored-fault frames. */
  readonly faultSignals: Map<number, string[]>;
  readonly warningSignals: Map<number, string[]>;
  /** Fault candidates on LATCHED_FAULT_FRAMES (held until cleared). */
  readonly latchedSignals: Map<number, string[]>;
  /** Fault candidates on HISTORY_FAULT_FRAMES (past faults, not live). */
  readonly historySignals: Map<number, string[]>;

  constructor(json: DbcJson) {
    this.messages = new Map(json.messages.map((m) => [m.id, m]));
    const faults = [...toIdMap(json.faultSignals)];
    const stored = (id: number) => LATCHED_FAULT_FRAMES.has(id) || HISTORY_FAULT_FRAMES.has(id);
    this.faultSignals = new Map(faults.filter(([id]) => !stored(id)));
    this.latchedSignals = new Map(faults.filter(([id]) => LATCHED_FAULT_FRAMES.has(id)));
    this.historySignals = new Map(faults.filter(([id]) => HISTORY_FAULT_FRAMES.has(id)));
    this.warningSignals = new Map(
      [...toIdMap(json.warningSignals)].filter(([id]) => !stored(id)),
    );
  }

  message(id: number): DbcMessage | undefined {
    return this.messages.get(id);
  }

  signal(id: number, name: string): DbcSignal | undefined {
    return this.messages.get(id)?.signals.find((s) => s.name === name);
  }

  /**
   * A signal's raw integer (before scaling or choice labels), or null if the
   * message/signal is unknown or the data is too short.  Matches the TUI's
   * _as_int on cantools values.
   */
  raw(id: number, data: Uint8Array, signal: string): number | null {
    const msg = this.messages.get(id);
    const sig = msg?.signals.find((s) => s.name === signal);
    if (!msg || !sig || data.length < msg.length) return null;
    return Number(extractRaw(sig, data));
  }

  decode(id: number, data: Uint8Array): Decoded | null {
    const msg = this.messages.get(id);
    if (!msg || data.length < msg.length) return null;
    const signals: Record<string, SignalValue> = {};
    for (const sig of msg.signals) {
      signals[sig.name] = decodeSignal(sig, data);
    }
    return { name: msg.name, signals };
  }
}

function toIdMap(obj: Record<string, string[]>): Map<number, string[]> {
  const out = new Map<number, string[]>();
  for (const [k, names] of Object.entries(obj)) {
    const id = Number(k);
    const kept = names.filter((n) => !isIgnoredAlert(id, n));
    if (kept.length) out.set(id, kept);
  }
  return out;
}

export function decodeSignal(sig: DbcSignal, data: Uint8Array): SignalValue {
  const raw = extractRaw(sig, data);
  if (sig.choices) {
    const label = sig.choices[String(raw)];
    if (label !== undefined) return label;
  }
  // Same operation order as cantools' LinearConversion: raw * scale + offset.
  return Number(raw) * sig.scale + sig.offset;
}

/** Network (MSB-first) bit index of a cantools big-endian start bit. */
function sawtoothToNetwork(start: number): number {
  return 8 * Math.floor(start / 8) + (7 - (start % 8));
}

/**
 * Read a signal's raw integer.  Signals up to 52 bits use plain numbers;
 * wider ones (the DBC has a few 64-bit signals) go through BigInt so no
 * precision is lost before scaling.
 */
export function extractRaw(sig: DbcSignal, data: Uint8Array): number | bigint {
  const wide = sig.length > 52;
  let value = 0n;
  let small = 0;
  for (let i = 0; i < sig.length; i++) {
    let bit: number;
    if (sig.bigEndian) {
      const pos = sawtoothToNetwork(sig.start) + i; // MSB first
      bit = (data[pos >> 3] >> (7 - (pos & 7))) & 1;
    } else {
      // Little endian: value bit (length-1-i) lives at start + (length-1-i).
      const pos = sig.start + (sig.length - 1 - i);
      bit = (data[pos >> 3] >> (pos & 7)) & 1;
    }
    if (wide) value = (value << 1n) | BigInt(bit);
    else small = small * 2 + bit;
  }

  if (wide) {
    if (sig.signed && value >> BigInt(sig.length - 1)) value -= 1n << BigInt(sig.length);
    // Keep exact integers as bigint only when they cannot fit a double.
    return Number.isSafeInteger(Number(value)) ? Number(value) : value;
  }
  if (sig.signed && small >= 2 ** (sig.length - 1)) small -= 2 ** sig.length;
  return small;
}
