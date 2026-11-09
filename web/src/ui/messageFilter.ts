/**
 * LCARS button block for narrowing the signal table by system and message.
 *
 * Row 1: ALL plus one button per system with traffic (BMS, PCU, VCU…),
 *        grouped by the DBC sender of each message.
 * Row 2: one toggle per message of the selected system, labelled by hex ID
 *        or message name (switchable).  Several can be on at once; none on
 *        means the whole system.
 */

import type { Dbc } from "../can/dbc";
import { hexId } from "../can/format";

export const OTHER = "OTHER";

/** Systems in the order the TUI's sidebar lists them; the rest follow A–Z. */
const SYSTEM_ORDER = ["BMS", "PCU", "VCU", "CHG", "CDCM", "ABS", "ESP", "PAS", "TPMS", "RCM", "RAC"];

/** Senders that aren't a system on the car. */
const NOT_A_SYSTEM = new Set(["RESERVED_FRAMES", "DiagnosticTester", "ZD"]);

/** LCARS chrome colours (never the status yellow/red/green), cycled per system. */
const SYSTEM_COLOURS = ["orange", "peach", "lilac", "teal", "periwinkle", "blue", "tan"];

export type LabelMode = "hex" | "name";

/** The system a message belongs to: its DBC sender, or OTHER. */
export function systemOf(dbc: Dbc, id: number): string {
  const sender = dbc.message(id)?.senders[0];
  return sender && !NOT_A_SYSTEM.has(sender) ? sender.toUpperCase() : OTHER;
}

/** Group IDs by system, systems in display order and IDs ascending. */
export function groupBySystem(dbc: Dbc, ids: Iterable<number>): Map<string, number[]> {
  const groups = new Map<string, number[]>();
  for (const id of ids) {
    const sys = systemOf(dbc, id);
    if (!groups.has(sys)) groups.set(sys, []);
    groups.get(sys)!.push(id);
  }
  const rank = (s: string) => {
    if (s === OTHER) return [2, s] as const;
    const i = SYSTEM_ORDER.indexOf(s);
    return i >= 0 ? ([0, String(i).padStart(2, "0")] as const) : ([1, s] as const);
  };
  const sorted = [...groups].sort(([a], [b]) => {
    const [ra, ka] = rank(a);
    const [rb, kb] = rank(b);
    return ra - rb || ka.localeCompare(kb);
  });
  return new Map(sorted.map(([s, list]) => [s, list.sort((x, y) => x - y)]));
}

export function messageLabel(dbc: Dbc, id: number, mode: LabelMode): string {
  const name = dbc.message(id)?.name;
  return mode === "name" && name ? name : hexId(id);
}

export class MessageFilter {
  /** Selected system, or null for ALL. */
  system: string | null = null;
  /** Selected messages within the system; empty = the whole system. */
  readonly selected = new Set<number>();
  labelMode: LabelMode = "hex";

  private groups = new Map<string, number[]>();
  private colours = new Map<string, string>();
  private idsKey = "";

  private readonly systemsRow: HTMLElement;
  private readonly messagesRow: HTMLElement;
  private readonly modeBtns: HTMLButtonElement[];

  /** Called whenever the selection changes. */
  onChange: () => void = () => {};

  constructor(
    root: HTMLElement,
    private readonly dbc: Dbc,
  ) {
    root.innerHTML =
      `<div class="mf-row mf-systems" role="group" aria-label="Systems"></div>` +
      `<div class="mf-row mf-messages" role="group" aria-label="Messages"></div>` +
      `<div class="seg mf-mode" role="group" aria-label="Message labels">` +
      `<button type="button" data-mode="hex">Hex ID</button>` +
      `<button type="button" data-mode="name">Name</button></div>`;
    this.systemsRow = root.querySelector(".mf-systems")!;
    this.messagesRow = root.querySelector(".mf-messages")!;
    this.modeBtns = [...root.querySelectorAll<HTMLButtonElement>(".mf-mode button")];
    for (const b of this.modeBtns) {
      b.addEventListener("click", () => this.setLabelMode(b.dataset.mode as LabelMode));
    }
    this.renderMode();
  }

  /** Whether a message ID passes the current selection. */
  matches(id: number): boolean {
    if (this.system === null) return true;
    if (systemOf(this.dbc, id) !== this.system) return false;
    return this.selected.size === 0 || this.selected.has(id);
  }

  /** Refresh the buttons for the IDs seen so far (cheap when nothing new). */
  update(ids: Iterable<number>): void {
    const list = [...ids].sort((a, b) => a - b);
    const key = list.join(",");
    if (key === this.idsKey) return;
    this.idsKey = key;
    this.groups = groupBySystem(this.dbc, list);
    let i = 0;
    for (const sys of this.groups.keys()) {
      if (!this.colours.has(sys)) this.colours.set(sys, SYSTEM_COLOURS[i % SYSTEM_COLOURS.length]);
      i++;
    }
    // A selection whose messages are gone (new trace, cleared store) resets.
    if (this.system !== null && !this.groups.has(this.system)) this.selectSystem(null, false);
    for (const id of [...this.selected]) if (!list.includes(id)) this.selected.delete(id);
    this.renderSystems();
    this.renderMessages();
  }

  selectSystem(system: string | null, notify = true): void {
    this.system = system;
    this.selected.clear();
    this.renderSystems();
    this.renderMessages();
    if (notify) this.onChange();
  }

  toggleMessage(id: number): void {
    if (this.selected.has(id)) this.selected.delete(id);
    else this.selected.add(id);
    this.renderMessages();
    this.onChange();
  }

  setLabelMode(mode: LabelMode): void {
    this.labelMode = mode;
    this.renderMode();
    this.renderMessages();
  }

  private renderMode(): void {
    for (const b of this.modeBtns) b.setAttribute("aria-pressed", String(b.dataset.mode === this.labelMode));
  }

  private renderSystems(): void {
    const btn = (label: string, sys: string | null, count: number, colour: string) =>
      `<button type="button" class="mf-btn mf-sys lc-${colour}" data-sys="${sys ?? ""}" ` +
      `aria-pressed="${this.system === sys}"><span>${label}</span><span class="mf-count">${count}</span></button>`;
    const total = [...this.groups.values()].reduce((n, l) => n + l.length, 0);
    this.systemsRow.innerHTML =
      btn("All", null, total, "orange") +
      [...this.groups].map(([sys, ids]) => btn(sys, sys, ids.length, this.colours.get(sys)!)).join("");
    this.systemsRow.querySelectorAll<HTMLButtonElement>(".mf-sys").forEach((b) =>
      b.addEventListener("click", () => this.selectSystem(b.dataset.sys || null)),
    );
  }

  private renderMessages(): void {
    const ids = this.system === null ? [] : (this.groups.get(this.system) ?? []);
    this.messagesRow.hidden = ids.length === 0;
    const colour = this.system ? this.colours.get(this.system) : "orange";
    this.messagesRow.style.setProperty("--sys-active", `var(--lc-${colour})`);
    this.messagesRow.innerHTML = ids
      .map((id) => {
        const other = messageLabel(this.dbc, id, this.labelMode === "hex" ? "name" : "hex");
        return (
          `<button type="button" class="mf-btn mf-msg lc-${colour}${this.labelMode === "hex" ? " mf-hex" : ""}" data-id="${id}" ` +
          `aria-pressed="${this.selected.has(id)}" title="${other}">` +
          `${messageLabel(this.dbc, id, this.labelMode)}</button>`
        );
      })
      .join("");
    this.messagesRow.querySelectorAll<HTMLButtonElement>(".mf-msg").forEach((b) =>
      b.addEventListener("click", () => this.toggleMessage(Number(b.dataset.id))),
    );
  }
}
