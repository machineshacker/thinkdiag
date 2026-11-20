/**
 * Signal table that patches rows in place.  Rows are created once per
 * message ID, kept sorted by ID, and only the cells of dirty messages are
 * rewritten on each render, so high frame rates don't rebuild the DOM.
 */

import type { Dbc } from "../can/dbc";
import { isSignalFaulted } from "../can/faults";
import { formatValue, hexBytes, hexId } from "../can/format";
import type { MessageState, SignalStore } from "../state/store";

interface MessageRows {
  id: number;
  head: HTMLTableRowElement;
  count: HTMLTableCellElement;
  period: HTMLTableCellElement;
  /** Raw-bytes cell, used for IDs the DBC doesn't know. */
  raw: HTMLTableCellElement | null;
  signals: Map<string, { row: HTMLTableRowElement; value: HTMLTableCellElement }>;
  searchText: string;
}

export class SignalTable {
  private rows = new Map<number, MessageRows>();
  private order: number[] = [];
  private filter = "";
  private idFilter: ((id: number) => boolean) | null = null;

  constructor(
    private readonly tbody: HTMLTableSectionElement,
    private readonly dbc: Dbc,
  ) {}

  render(store: SignalStore): void {
    const { ids, cleared } = store.takeDirty();
    if (cleared) this.reset();
    for (const id of ids) {
      const state = store.messages.get(id);
      if (state) this.update(state);
    }
  }

  setFilter(text: string): void {
    this.filter = text.trim().toLowerCase();
    for (const rows of this.rows.values()) this.applyFilter(rows);
  }

  /** Restrict rows to message IDs the predicate accepts (null = all). ANDed with the text filter. */
  setIdFilter(pred: ((id: number) => boolean) | null): void {
    this.idFilter = pred;
    for (const rows of this.rows.values()) this.applyFilter(rows);
  }

  get size(): number {
    return this.rows.size;
  }

  /** Message rows currently shown. */
  get visibleCount(): number {
    let n = 0;
    for (const rows of this.rows.values()) if (!rows.head.hidden) n++;
    return n;
  }

  private reset(): void {
    this.tbody.replaceChildren();
    this.rows.clear();
    this.order = [];
  }

  private update(state: MessageState): void {
    const rows = this.rows.get(state.id) ?? this.create(state.id);
    rows.count.textContent = String(state.count);
    rows.period.textContent = state.periodMs === null ? "" : `${state.periodMs.toFixed(0)} ms`;
    if (rows.raw) rows.raw.textContent = hexBytes(state.data);
    const faults = this.dbc.faultSignals.get(state.id);
    for (const [name, cells] of rows.signals) {
      const value = state.decoded?.signals[name];
      cells.value.textContent = value === undefined ? "—" : formatValue(value);
      cells.value.classList.toggle(
        "fault",
        value !== undefined && !!faults?.includes(name) && isSignalFaulted(value),
      );
    }
  }

  private create(id: number): MessageRows {
    const msg = this.dbc.message(id);
    const head = document.createElement("tr");
    head.className = msg ? "msg" : "msg unknown";
    const idCell = cell(hexId(id), "id");
    const nameCell = cell(msg?.name ?? "(not in DBC)");
    const raw = msg ? null : cell("", "num mono");
    const count = cell("", "num");
    const period = cell("", "num");
    head.append(idCell, nameCell, raw ?? cell(""), cell(""), count, period);

    const rows: MessageRows = {
      id,
      head,
      count,
      period,
      raw,
      signals: new Map(),
      searchText: `${hexId(id).toLowerCase()} ${id} ${msg?.name.toLowerCase() ?? ""}`,
    };

    const fragment = document.createDocumentFragment();
    fragment.append(head);
    for (const sig of msg?.signals ?? []) {
      const row = document.createElement("tr");
      row.className = "sig";
      row.dataset.signal = sig.name.toLowerCase();
      const value = cell("—", "value num");
      row.append(cell(""), cell(sig.name), value, cell(sig.unit), cell(""), cell(""));
      rows.signals.set(sig.name, { row, value });
      fragment.append(row);
    }

    // Insert before the first message with a higher ID to keep the table sorted.
    const at = upperBound(this.order, id);
    const before = at < this.order.length ? this.rows.get(this.order[at])!.head : null;
    this.tbody.insertBefore(fragment, before);
    this.order.splice(at, 0, id);
    this.rows.set(id, rows);
    this.applyFilter(rows);
    return rows;
  }

  private applyFilter(rows: MessageRows): void {
    if (this.idFilter && !this.idFilter(rows.id)) {
      rows.head.hidden = true;
      for (const { row } of rows.signals.values()) row.hidden = true;
      return;
    }
    const f = this.filter;
    if (!f || rows.searchText.includes(f)) {
      rows.head.hidden = false;
      for (const { row } of rows.signals.values()) row.hidden = false;
      return;
    }
    let any = false;
    for (const { row } of rows.signals.values()) {
      const hit = row.dataset.signal!.includes(f);
      row.hidden = !hit;
      any ||= hit;
    }
    rows.head.hidden = !any;
  }
}

function cell(text: string, className = ""): HTMLTableCellElement {
  const td = document.createElement("td");
  td.textContent = text;
  if (className) td.className = className;
  return td;
}

function upperBound(sorted: number[], x: number): number {
  let lo = 0;
  let hi = sorted.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] <= x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}
