/**
 * Dashboard gauge and chart configuration, ported from think_diag.tui
 * (PERFORMANCE_GAUGE_CONFIG, *_GRAPH_IDS, gauge_zone_level) plus the
 * gauge model that turns a raw signal into what a gauge should show.
 */

import type { Dbc } from "../can/dbc";

export type ZoneLevel = "warn" | "crit";
/** [lo, hi, level]; null bounds are open-ended. Matches the TUI's tuples. */
export type Zone = [lo: number | null, hi: number | null, level: ZoneLevel];

export interface GaugeConfig {
  label: string;
  frameId: number;
  signal: string;
  /** vmin > vmax gives a reversed scale (DOD). */
  vmin: number;
  vmax: number;
  unit: string;
  /** Decimal places for the readout (the TUI's fmt ".1f" → 1). */
  decimals: number;
  zones?: Zone[];
  /** "reserve": 0–100% power reserve computed from sys_current. */
  kind?: "reserve";
  rawUnit?: string;
}

/** 100% reserve at 0 A drawn, 0% at this many amps drawn. */
export const POWER_RESERVE_MAX_AMPS = 73.5;

/** A gauge greys out when its frame hasn't been seen for this long. */
export const GAUGE_STALE_AFTER_S = 2.5;

// NOTE: zone thresholds are the TUI's conservative placeholders, not
// values from Think service docs.
export const PERFORMANCE_GAUGES: GaugeConfig[] = [
  {
    label: "Pack voltage",
    frameId: 0x301,
    signal: "sys_voltage",
    vmin: 240,
    vmax: 405,
    unit: "V",
    decimals: 1,
    zones: [
      [null, 260, "crit"],
      [260, 285, "warn"],
      [395, null, "warn"],
    ],
  },
  {
    label: "Power reserve",
    frameId: 0x301,
    signal: "sys_current",
    vmin: 0,
    vmax: 100,
    unit: "%",
    kind: "reserve",
    rawUnit: "A",
    decimals: 0,
    zones: [
      [null, 10, "crit"],
      [10, 25, "warn"],
    ],
  },
  {
    label: "Ambient temp",
    frameId: 0x263,
    signal: "SLI_AmbientTemperature",
    vmin: -10,
    vmax: 50,
    unit: "°C",
    decimals: 1,
    zones: [
      [null, 0, "warn"],
      [40, null, "warn"],
    ],
  },
  {
    label: "Pack temp",
    frameId: 0x301,
    signal: "sys_tempMean",
    vmin: -10,
    vmax: 50,
    unit: "°C",
    decimals: 1,
    zones: [
      [null, 0, "warn"],
      [40, 45, "warn"],
      [45, null, "crit"],
    ],
  },
  {
    label: "Depth of discharge",
    frameId: 0x301,
    signal: "sys_dod",
    vmin: 100,
    vmax: 0,
    unit: "%",
    decimals: 0,
    zones: [
      [80, 90, "warn"],
      [90, null, "crit"],
    ],
  },
  {
    label: "Vehicle speed",
    frameId: 0x263,
    signal: "VehicleSpeed",
    vmin: 0,
    vmax: 140,
    unit: "kph",
    decimals: 0,
  },
];

/** Port of gauge_zone_level: "crit" wins over "warn". */
export function gaugeZoneLevel(value: number | null, zones?: Zone[]): ZoneLevel | null {
  if (value === null || !zones?.length) return null;
  let level: ZoneLevel | null = null;
  for (const [lo, hi, lvl] of zones) {
    if ((lo === null || value >= lo) && (hi === null || value < hi)) {
      if (lvl === "crit") return "crit";
      level = lvl;
    }
  }
  return level;
}

export interface GaugeModel {
  config: GaugeConfig;
  /** Value in gauge units (reserve % for the reserve gauge), or null if unseen. */
  value: number | null;
  /** Position along the arc, clamped to 0..1; null when there is no value. */
  frac: number | null;
  outOfRange: "below" | "above" | null;
  level: ZoneLevel | null;
  stale: boolean;
  /** Seconds since the frame was last seen (when stale). */
  ageS: number | null;
  /** Secondary readout, e.g. raw amps behind the reserve %. */
  secondary: string;
}

/**
 * What a gauge shows for a raw decoded value, following _render_gauge:
 * reserve conversion, zone level, out-of-range arrows (which count as a
 * warning when no zone applies), and staleness.
 */
export function gaugeModel(
  config: GaugeConfig,
  raw: number | null,
  ageS: number | null,
): GaugeModel {
  let value = raw;
  let secondary = "";
  if (config.kind === "reserve" && raw !== null) {
    const drawn = Math.max(0, raw);
    value = Math.max(0, Math.min(100, 100 * (1 - drawn / POWER_RESERVE_MAX_AMPS)));
    secondary = `${raw.toFixed(1)} ${config.rawUnit ?? ""}`.trim();
  }

  let frac: number | null = null;
  let outOfRange: GaugeModel["outOfRange"] = null;
  if (value !== null && config.vmax !== config.vmin) {
    const f = (value - config.vmin) / (config.vmax - config.vmin);
    if (f < 0) outOfRange = "below";
    else if (f > 1) outOfRange = "above";
    frac = Math.max(0, Math.min(1, f));
  }

  let level = gaugeZoneLevel(value, config.zones);
  if (outOfRange && level === null) level = "warn";
  const stale = value !== null && ageS !== null && ageS >= GAUGE_STALE_AFTER_S;

  return { config, value, frac, outOfRange, level, stale, ageS: stale ? ageS : null, secondary };
}

// ---------------------------------------------------------------------------
// Chart groups
// ---------------------------------------------------------------------------

export interface ChartSignal {
  frameId: number;
  signal: string;
  unit: string;
  message: string;
  key: string;
}

export interface ChartGroup {
  id: string;
  label: string;
  frameIds: number[];
  /** Explicit signal list; otherwise every numeric signal of frameIds. */
  signals?: [frameId: number, signal: string][];
  /** Signal names selected when the group is first shown. */
  defaults: string[];
}

export const CHART_GROUPS: ChartGroup[] = [
  {
    id: "performance",
    label: "Performance",
    frameIds: [0x301, 0x263],
    signals: PERFORMANCE_GAUGES.map((g) => [g.frameId, g.signal]),
    defaults: ["sys_voltage", "sys_current"],
  },
  {
    id: "charge",
    label: "Charge / discharge",
    // CHARGE_DISCHARGE_GRAPH_IDS: 0x306 is left out, as in the TUI.
    frameIds: [0x301, 0x302, 0x352, 0x353, 0x354, 0x355],
    defaults: ["sys_voltage", "sys_current"],
  },
];

export const signalKey = (frameId: number, signal: string) => `${frameId}:${signal}`;

/**
 * Port of _build_graphable_signals: numeric signals only, skipping enums
 * (choices) and single-bit flags, in frame-ID then DBC order.
 */
export function graphableSignals(dbc: Dbc, group: ChartGroup): ChartSignal[] {
  const out: ChartSignal[] = [];
  const add = (frameId: number, name: string) => {
    const msg = dbc.message(frameId);
    const sig = msg?.signals.find((s) => s.name === name);
    if (!msg || !sig) return;
    out.push({ frameId, signal: name, unit: sig.unit, message: msg.name, key: signalKey(frameId, name) });
  };
  if (group.signals) {
    for (const [fid, name] of group.signals) add(fid, name);
    return out;
  }
  for (const fid of [...group.frameIds].sort((a, b) => a - b)) {
    for (const sig of dbc.message(fid)?.signals ?? []) {
      if (sig.choices || sig.length <= 1) continue;
      add(fid, sig.name);
    }
  }
  return out;
}

/** Every frame ID any chart group records. */
export const CHART_FRAME_IDS = new Set(CHART_GROUPS.flatMap((g) => g.frameIds));
