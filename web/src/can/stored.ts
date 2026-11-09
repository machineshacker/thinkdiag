/**
 * Frames that report stored faults rather than live ones.  Their fault
 * signals are kept out of the live faults/warnings lists and shown in
 * their own sidebar sections:
 *
 * - Latched: the BMS holds these until they are cleared, so they may still
 *   matter now even if the condition has gone.
 * - History: faults seen since the last clear; a record, not a live state.
 */

export interface StoredSource {
  /** Sub-heading in its list (shown when a list has several sources). */
  label: string;
  /** Redundant name parts dropped in the list (the heading says them). */
  strip: RegExp;
}

export const LATCHED_FAULT_SOURCES = new Map<number, StoredSource>([
  // BMS_Diagnostic_Faults_2: Latched_Flt_*
  [0x722, { label: "BMS latched faults", strip: /^Latched_Flt_/g }],
]);

export const HISTORY_FAULT_SOURCES = new Map<number, StoredSource>([
  // VCU_Stored_SC_Errors: VCUStored<Output>SC
  [0x443, { label: "VCU stored short circuits", strip: /^VCUStored|SC$/g }],
  // VCU_Stored_OC_Errors: VCUStored<Output>OC
  [0x444, { label: "VCU stored open circuits", strip: /^VCUStored|OC$/g }],
  // BMS_Diagnostic_Faults_3: History_Flt_* (faults seen since last clear)
  [0x723, { label: "BMS fault history", strip: /^History_Flt_/g }],
]);

export const LATCHED_FAULT_FRAMES = new Set(LATCHED_FAULT_SOURCES.keys());
export const HISTORY_FAULT_FRAMES = new Set(HISTORY_FAULT_SOURCES.keys());

/** Display name for a stored-fault signal, e.g. VCUStoredMILLightOC → MILLight. */
export function storedLabel(frameId: number, signal: string): string {
  const src = LATCHED_FAULT_SOURCES.get(frameId) ?? HISTORY_FAULT_SOURCES.get(frameId);
  return (src ? signal.replace(src.strip, "") : signal) || signal;
}
