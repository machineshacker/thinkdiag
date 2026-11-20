import "@fontsource/antonio/400.css";
import "@fontsource/antonio/600.css";
import "@fontsource/antonio/700.css";
import "./style.css";
import { Dbc, type DbcJson } from "./can/dbc";
import { formatValue, hexBytes, hexId } from "./can/format";
import type { ProtocolName } from "./can/protocols";
import { parseTrc, TrcRecorder, type CanFrame } from "./can/trc";
import dbcJson from "./generated/thinkcan.json";
import { SerialCanAdapter } from "./serial/webserial";
import { TracePlayer } from "./state/player";
import { SignalStore, type SignalAlert } from "./state/store";
import { HISTORY_FAULT_SOURCES, storedLabel } from "./can/stored";
import { HistoryRecorder } from "./charts/recorder";
import { CHART_FRAME_IDS, gaugeRaw, gaugeZeroReason, PERFORMANCE_GAUGES } from "./dashboard/config";
import { ChartView } from "./ui/charts";
import { GaugeGrid } from "./ui/gauges";
import { MessageFilter, type LabelMode } from "./ui/messageFilter";
import { SignalTable } from "./ui/signalTable";
import { carFaultState } from "./faults/carStatus";
import { ResetController } from "./faults/resets";
import { FaultPanel, type LinkMode } from "./ui/faultPanel";
import { systemOf } from "./ui/messageFilter";

const $ = <T extends HTMLElement = HTMLElement>(id: string) =>
  document.getElementById(id) as T;

const dbc = new Dbc(dbcJson as DbcJson);
const store = new SignalStore(dbc);
const table = new SignalTable($<HTMLTableSectionElement>("signal-rows"), dbc);
const messageFilter = new MessageFilter($("message-filter"), dbc);
messageFilter.onChange = () => table.setIdFilter((id) => messageFilter.matches(id));
try {
  const mode = localStorage.getItem("think-diag:label-mode");
  if (mode === "hex" || mode === "name") messageFilter.setLabelMode(mode as LabelMode);
} catch {
  /* storage unavailable */
}
$("message-filter").addEventListener("click", () => {
  try {
    localStorage.setItem("think-diag:label-mode", messageFilter.labelMode);
  } catch {
    /* storage unavailable */
  }
});
const adapter = new SerialCanAdapter();

// BMS / CDCM resets (ported from the TUI).  Transmitted frames go in any
// running recording as Tx, and in the raw log.
const resets = new ResetController({
  send: async (frame) => {
    await adapter.send(frame);
    recorder?.write(frame, "Tx");
    logRaw(frame, performance.now(), "Tx");
  },
  setTimeout: (fn, ms) => setTimeout(fn, ms),
  forget: (ids) => store.forget(ids),
});
let faultPanel: FaultPanel | null = null;
const history = new HistoryRecorder(CHART_FRAME_IDS);
const gauges = new GaugeGrid($("gauges"), PERFORMANCE_GAUGES);
const charts = new ChartView($("charts"), dbc, history);

let player: TracePlayer | null = null;
let recorder: TrcRecorder | null = null;
const rawLines: string[] = [];
const RAW_MAX = 200;
let rawDirty = false;

// ---------------------------------------------------------------------------
// Frame intake
// ---------------------------------------------------------------------------

function logRaw(frame: CanFrame, tMs: number, dir: "Rx" | "Tx" = "Rx"): void {
  rawLines.push(
    `${(tMs / 1000).toFixed(3).padStart(10)}  ${dir}  ${hexId(frame.id)}  [${frame.data.length}]  ${hexBytes(frame.data)}`,
  );
  if (rawLines.length > RAW_MAX * 2) rawLines.splice(0, rawLines.length - RAW_MAX);
  rawDirty = true;
}

adapter.onFrames = (frames) => {
  const t = performance.now();
  for (const f of frames) {
    store.ingest(f, t);
    resets.onFrame(f);
    history.record(f.id, store.messages.get(f.id)?.decoded ?? null, t / 1000);
    recorder?.write(f);
    logRaw(f, t);
  }
};

adapter.onClose = (error) => {
  stopRecording();
  setStatus("idle", "Disconnected");
  $("connect").hidden = false;
  $("disconnect").hidden = true;
  $<HTMLButtonElement>("record").disabled = true;
  if (error) showError(`Adapter closed: ${errorText(error)}`);
};

// ---------------------------------------------------------------------------
// Live connection
// ---------------------------------------------------------------------------

$("connect").addEventListener("click", async () => {
  hideError();
  closeTrace();
  try {
    const info = await adapter.connect({
      baudRate: Number($<HTMLSelectElement>("baud").value),
      protocol: $<HTMLSelectElement>("protocol").value as ProtocolName | "auto",
      ch340Only: $<HTMLInputElement>("ch340-only").checked,
    });
    store.clear();
    history.clear();
    charts.setTraceMode(false);
    rawLines.length = 0;
    const usb =
      info.usbVendorId !== undefined
        ? ` · ${info.usbVendorId.toString(16).padStart(4, "0")}:${(info.usbProductId ?? 0).toString(16).padStart(4, "0")}`
        : "";
    setStatus("live", `Live · ${info.protocol} @ ${info.baudRate.toLocaleString()} baud${usb}`);
    $("connect").hidden = true;
    $("disconnect").hidden = false;
    $<HTMLButtonElement>("record").disabled = false;
  } catch (err) {
    // Closing the picker without choosing a port is not an error worth showing.
    if (err instanceof DOMException && err.name === "NotFoundError") return;
    showError(`Could not connect: ${errorText(err)}`);
    await adapter.disconnect();
  }
});

$("disconnect").addEventListener("click", () => void adapter.disconnect());

// Raw frames fold away; remember whether it was open.
const rawlog = $<HTMLDetailsElement>("rawlog");
try {
  rawlog.open = localStorage.getItem("think-diag:rawlog-open") === "1";
} catch {
  /* storage unavailable */
}
rawlog.addEventListener("toggle", () => {
  rawDirty = true;
  try {
    localStorage.setItem("think-diag:rawlog-open", rawlog.open ? "1" : "0");
  } catch {
    /* storage unavailable */
  }
});

// The "Open trace" rail button is a <label>; make it keyboard-operable.
$("open-trace").addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    $("trace-file").click();
  }
});

// ---------------------------------------------------------------------------
// Recording (live traffic → .trc download)
// ---------------------------------------------------------------------------

$("record").addEventListener("click", () => {
  if (recorder) stopRecording();
  else {
    recorder = new TrcRecorder();
    $("record").classList.add("recording");
  }
});

function stopRecording(): void {
  if (!recorder) return;
  const rec = recorder;
  recorder = null;
  $("record").classList.remove("recording");
  $("record").textContent = "Record";
  if (rec.msgCount === 0) return;
  const url = URL.createObjectURL(rec.toBlob());
  const a = document.createElement("a");
  a.href = url;
  a.download = rec.filename();
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// ---------------------------------------------------------------------------
// Trace playback
// ---------------------------------------------------------------------------

$<HTMLInputElement>("trace-file").addEventListener("change", async (e) => {
  const input = e.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = ""; // allow reopening the same file
  if (!file) return;
  hideError();
  if (adapter.connected) await adapter.disconnect();
  const frames = parseTrc(await file.text());
  if (!frames.length) {
    showError(`${file.name} contains no .trc frames.`);
    return;
  }
  rawLines.length = 0;
  player = new TracePlayer(file.name, frames, store);
  history.loadTrace(frames, dbc);
  charts.setTraceMode(true);
  $("playback").hidden = false;
  setStatus("trace", `Trace · ${file.name} · ${frames.length.toLocaleString()} frames`);
  updatePlayback();
});

$("play").addEventListener("click", () => {
  if (!player) return;
  if (player.playing) player.pause();
  else player.play();
  updatePlayback();
});

$<HTMLInputElement>("seek").addEventListener("input", (e) => {
  if (!player) return;
  const frac = Number((e.target as HTMLInputElement).value) / 1000;
  seekTo(player.startMs + frac * (player.endMs - player.startMs));
});

charts.onSeek = (tS) => seekTo(tS * 1000);

function seekTo(ms: number): void {
  if (!player) return;
  player.seek(ms);
  rawLines.length = 0;
  rawDirty = true;
  updatePlayback();
  lastCharts = 0; // redraw the chart cursor now
}

$<HTMLSelectElement>("speed").addEventListener("change", (e) => {
  if (player) player.speed = Number((e.target as HTMLSelectElement).value);
});

$("close-trace").addEventListener("click", closeTrace);

function closeTrace(): void {
  if (!player) return;
  player = null;
  store.clear();
  history.clear();
  charts.setTraceMode(false);
  rawLines.length = 0;
  rawDirty = true;
  $("playback").hidden = true;
  setStatus("idle", "Disconnected");
}

function updatePlayback(): void {
  if (!player) return;
  const span = player.endMs - player.startMs || 1;
  $("play").textContent = player.playing ? "❚❚" : "▶";
  $("play").setAttribute("aria-label", player.playing ? "Pause" : "Play");
  const seek = $<HTMLInputElement>("seek");
  if (document.activeElement !== seek) {
    seek.value = String(Math.round(((player.positionMs - player.startMs) / span) * 1000));
  }
  $("clock").textContent =
    `${((player.positionMs - player.startMs) / 1000).toFixed(1)} / ${(span / 1000).toFixed(1)} s`;
}

// ---------------------------------------------------------------------------
// Rendering
// ---------------------------------------------------------------------------

$<HTMLInputElement>("filter").addEventListener("input", (e) =>
  table.setFilter((e.target as HTMLInputElement).value),
);

interface AlertListOptions {
  emptyText?: string;
  /** Name shown for a signal (defaults to the DBC name). */
  label?: (a: SignalAlert) => string;
  /** Sub-heading for an alert; a heading row is inserted whenever it changes. */
  group?: (a: SignalAlert) => string;
}

function renderAlerts(
  listId: string,
  countId: string,
  alerts: SignalAlert[],
  { emptyText = "None active", label = (a) => a.signal, group }: AlertListOptions = {},
): void {
  $(countId).textContent = String(alerts.length);
  const list = $(listId);
  if (!alerts.length) {
    list.innerHTML = `<li class="empty">${emptyText}</li>`;
    return;
  }
  const items: HTMLLIElement[] = [];
  let lastGroup: string | null = null;
  for (const a of alerts) {
    const g = group?.(a) ?? null;
    if (g !== null && g !== lastGroup) {
      const head = document.createElement("li");
      head.className = "group";
      head.textContent = g;
      items.push(head);
      lastGroup = g;
    }
    const li = document.createElement("li");
    const sig = document.createElement("div");
    sig.className = "sig";
    sig.textContent = `${hexId(a.id)} ${label(a)}`;
    const val = document.createElement("div");
    val.textContent = formatValue(a.value);
    li.append(sig, val);
    li.title = `${a.message}.${a.signal}`;
    items.push(li);
  }
  list.replaceChildren(...items);
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------

type View = "signals" | "gauges" | "charts" | "faults" | "about";
let view: View = "signals";
const TABS: View[] = ["signals", "gauges", "charts", "faults", "about"];

function showView(next: View, focus = false): void {
  view = next;
  document.querySelector<HTMLElement>(".layout")!.dataset.view = next;
  for (const v of TABS) {
    const tab = $(`tab-${v}`);
    tab.setAttribute("aria-selected", String(v === next));
    tab.tabIndex = v === next ? 0 : -1;
    $(`view-${v}`).hidden = v !== next;
    if (v === next && focus) tab.focus();
  }
  lastUi = 0;
  lastCharts = 0;
  try {
    localStorage.setItem("think-diag:view", next);
  } catch {
    /* storage unavailable */
  }
}

for (const v of TABS) {
  const tab = $(`tab-${v}`);
  tab.addEventListener("click", () => showView(v));
  tab.addEventListener("keydown", (e) => {
    const i = TABS.indexOf(v);
    // Vertical rail on wide screens, horizontal row on narrow ones: accept both.
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      showView(TABS[(i + 1) % TABS.length], true);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      showView(TABS[(i + TABS.length - 1) % TABS.length], true);
    }
  });
}

// ---------------------------------------------------------------------------
// Fault status (rail button + view)
// ---------------------------------------------------------------------------

faultPanel = new FaultPanel($("fault-panel"), resets);
resets.onChange = () => faultPanel?.refresh();

/** Systems whose active and latched faults are shown on the fault view. */
const FAULT_VIEW_SYSTEMS = new Set(["BMS", "CDCM"]);

function renderFaultStatus(): void {
  const state = carFaultState(dbc, (id) => store.messages.get(id)?.data);
  resets.checkCdcmRelatch(state.cdcmReasons);

  // Rail button: blinks red in fault mode; the label says so too.
  const tab = $("tab-faults");
  tab.classList.toggle("fault-mode", state.faultMode);
  $("fault-mode-label").textContent = state.faultMode ? "Fault mode" : state.haveBms ? "Normal" : "No data";
  tab.setAttribute("aria-label", `Fault status: ${state.faultMode ? "car in fault mode" : "no fault mode"}`);

  if (view !== "faults") return;
  const link: LinkMode = player ? "trace" : adapter.connected ? "live" : "offline";
  const related = [...store.activeFaults(), ...store.latchedFaults()].filter((a) =>
    FAULT_VIEW_SYSTEMS.has(systemOf(dbc, a.id)),
  );
  faultPanel!.update(state, link, related);
}

// ---------------------------------------------------------------------------
// Dashboard inputs
// ---------------------------------------------------------------------------

/** Seconds since a frame was last seen, on the active clock (live or trace). */
function frameAge(lastMs: number): number {
  return ((player ? player.positionMs : performance.now()) - lastMs) / 1000;
}

function renderGauges(): void {
  gauges.update((cfg) => {
    const msg = store.messages.get(cfg.frameId);
    const { raw, secondary } = gaugeRaw(cfg, msg?.decoded?.signals);
    const zeroReason = gaugeZeroReason(cfg, (id) => store.messages.get(id)?.decoded?.signals);
    if (zeroReason !== null) {
      const has = msg && raw !== null;
      // Without the gauge's own frame, age it by the newest lockout frame.
      const lastMs = has
        ? msg.lastMs
        : Math.max(...cfg.zeroWhen!.map((c) => store.messages.get(c.frameId)?.lastMs ?? -Infinity));
      return { raw: has ? raw : null, ageS: frameAge(lastMs), zeroReason };
    }
    if (!msg || raw === null) return { raw: null, ageS: null };
    return { raw, ageS: frameAge(msg.lastMs), secondary };
  });
}

function renderCharts(): void {
  if (player) {
    charts.render({
      kind: "trace",
      startS: player.startMs / 1000,
      endS: player.endMs / 1000,
      cursorS: player.positionMs / 1000,
    });
  } else {
    charts.render({ kind: "live", nowS: performance.now() / 1000 });
  }
}

const UI_INTERVAL_MS = 100;
const CHART_INTERVAL_MS = 250;
let lastFrame = performance.now();
let lastUi = 0;
let lastCharts = 0;
let lastTableSize = -1;

function frame(now: number): void {
  const dt = now - lastFrame;
  lastFrame = now;
  if (player?.playing) {
    // Cap dt so a backgrounded tab doesn't replay minutes of trace in one frame.
    const played = player.tick(Math.min(dt, 250));
    // At high speed thousands of frames can play per tick; only the tail is visible.
    for (const f of played.slice(-RAW_MAX)) logRaw(f, f.timeMs);
    if (!player.playing) updatePlayback();
  }

  if (now - lastUi >= UI_INTERVAL_MS) {
    lastUi = now;
    table.render(store);
    if (table.size !== lastTableSize) {
      // New IDs appeared (or the store was cleared): refresh the buttons.
      lastTableSize = table.size;
      messageFilter.update(store.messages.keys());
      table.setIdFilter((id) => messageFilter.matches(id));
    }
    if (view === "gauges") renderGauges();
    renderFaultStatus();
    if (view === "charts" && now - lastCharts >= CHART_INTERVAL_MS) {
      lastCharts = now;
      renderCharts();
    }
    renderAlerts("faults", "fault-count", store.activeFaults());
    renderAlerts("warnings", "warning-count", store.activeWarnings());
    renderAlerts("latched", "latched-count", store.latchedFaults(), {
      emptyText: "None latched",
      label: (a) => storedLabel(a.id, a.signal),
    });
    renderAlerts("history", "history-count", store.historyFaults(), {
      emptyText: "None recorded",
      label: (a) => storedLabel(a.id, a.signal),
      group: (a) => HISTORY_FAULT_SOURCES.get(a.id)?.label ?? a.message,
    });
    $("no-data").hidden = table.size > 0;
    $("frame-stats").textContent = `${table.size} IDs · ${store.totalFrames.toLocaleString()} frames`;
    if (recorder) $("record").textContent = `Stop (${recorder.msgCount.toLocaleString()})`;
    if (rawDirty) {
      if (rawLines.length > RAW_MAX) rawLines.splice(0, rawLines.length - RAW_MAX);
      $("raw").textContent = rawLines.slice().reverse().join("\n");
      rawDirty = false;
    }
    updatePlayback();
  }
  requestAnimationFrame(frame);
}

// ---------------------------------------------------------------------------
// Helpers / startup
// ---------------------------------------------------------------------------

function setStatus(state: "idle" | "live" | "trace", text: string): void {
  const el = $("status");
  el.dataset.state = state;
  el.textContent = text;
}

function showError(text: string): void {
  const el = $("error");
  el.textContent = text;
  el.hidden = false;
}

function hideError(): void {
  $("error").hidden = true;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

if (!SerialCanAdapter.supported()) {
  $("unsupported").hidden = false;
  $<HTMLButtonElement>("connect").disabled = true;
}

window.addEventListener("beforeunload", () => void adapter.disconnect());
try {
  const saved = localStorage.getItem("think-diag:view");
  if (saved && (TABS as string[]).includes(saved)) showView(saved as View);
} catch {
  /* storage unavailable */
}
requestAnimationFrame(frame);
