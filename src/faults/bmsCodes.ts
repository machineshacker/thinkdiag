/**
 * BMS status codes from EDL_Data00 (0x610), ported from think_diag.bms_codes.
 * Values sourced from Vehicle_CAN_Bus_Guide_V3.0 (BMS_Contactor_Conditions_Code
 * and BMS_Highest_Err_Reason).  Designators: (S) = Service Category Fault,
 * (K) = Key Cycle Category Fault.
 */

export const EDL_DATA00_ID = 0x610;

// BMS reset (clear service fault codes): 0x61E, acknowledged on 0x61F.
export const BMS_RESET_ID = 0x61e;
export const BMS_RESET_DATA = Uint8Array.from([0x04, 0x11, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]);
export const BMS_RESET_ACK_ID = 0x61f;
export const BMS_RESET_ACK_DATA = Uint8Array.from([0x04, 0x11, 0xaa, 0x00, 0x00, 0x00, 0x00, 0x00]);

export const CONTACTOR_CONDITIONS = new Map<number, string>([
  [0, "Conditions OK"],
  [1, "Loss Of Emergency Power Off Signal (K)"],
  [2, "All Internal Slave Data Not Received"],
  [3, "Cell Over Voltage (K)"],
  [4, "Cell Under Voltage (K)"],
  [5, "Pack Over Current (K)"],
  [6, "Pack Over Temperature (K)"],
  [7, "Pack Under Temperature (K)"],
  [8, "Circuit Board Over Temperature (K)"],
  [9, "PreCharge Retry Fault (K)"],
  [10, "PreCharge Short Circuit Fault (K)"],
  [11, "No PCU Data Received (Messages 310 and 311) (K)"],
  [12, "Airbag Deployed (K)"],
  [13, "Fuel Cutoff (Crash Event Notification) (K)"],
  [14, "PCU Fault"],
  [15, "Isolation Fault With Contactors On (K)"],
  [16, "Isolation Fault With Contactors Off (K)"],
  [17, "Low Voltage Pack Recover Mode"],
  [18, "Key Cycle Category Fault"],
  [19, "Service Category Fault"],
  [20, "Circuit Board Under Temperature (K)"],
  [21, "Powerup Self Test Fail (K)"],
  [22, "No CAN Contactor Request"],
  [23, "Secondary_ContB_Or_FuseB Fault (K)"],
  [24, "Contactor 1 Stuck On Fault (S)"],
  [25, "Contactor 2 Stuck On Fault (S)"],
  [26, "Fuel Cell Iso Fault"],
  [27, "Secondary Contactor Stuck On Fault (K)"],
  [28, "Latched Contactor Fault"],
  [29, "Contactor 1 Dropout Fault (K)"],
  [30, "Contactors Engaged During Shutdown"],
  [31, "Contactor 2 Dropout Fault (K)"],
  [32, "Contactor 1 Stuck Open Fault (K)"],
  [33, "Contactor 2 Stuck Open Fault (K)"],
  [34, "Secondary ContB Or FuseB Fault (K)"],
  [35, "Pack Overcurrent Regulation Fault (K)"],
  [36, "Aux Batt Undervoltage Fault"],
  [37, "Discharge During Charge Fault (K)"],
  [38, "Cell Voltage Connection Fault (S)"],
  [39, "Extreme Cell Undervoltage Fault (S)"],
  [40, "Both Current Sensors AD Fault"],
  [41, "Low Current Correlation Fault (K)"],
  [42, "High Current Correlation Fault (K)"],
  [43, "PTC Heater Fault (S)"],
  [44, "CellV Compare Fault (K)"],
  [45, "ModuleV To CellV Compare Fault (K)"],
  [46, "Low Module Voltage Fault (K)"],
]);

export const HIGHEST_ERR_REASON = new Map<number, string>([
  [0, "No Error"],
  [1, "PCU Fault"],
  [2, "No Charge Current"],
  [3, "Circuit Board Temperature Warning"],
  [4, "Current Limit On Low Temperature"],
  [5, "Current Limit On High Temperature"],
  [6, "External Isolation Fault"],
  [7, "Internal Isolation Fault"],
  [8, "Fuel Cutoff (Crash Event Notification)"],
  [9, "Airbag Deployed"],
  [10, "No PCU Data Received (Messages 310 and 311)"],
  [11, "PreCharge Short Circuit Fault"],
  [12, "PreCharge Retry Fault"],
  [13, "Circuit Board Over Temperature Fault"],
  [14, "Pack Under Temperature Fault"],
  [15, "Pack Over Temperature Fault"],
  [16, "Pack Over Current Fault"],
  [17, "Cell Under Voltage Fault"],
  [18, "Cell Over Voltage Fault"],
  [19, "Contactor 2 Stuck On Fault (S)"],
  [20, "Secondary Contactor Open Fault"],
  [21, "Loss Of Emergency Power Off Signal"],
  [22, "Circuit Board Under Temperature Fault"],
  [23, "Contactor 1 Stuck On Fault (S)"],
  [24, "Slave Data Not Received Fault"],
  [25, "Powerup Self Test Fault"],
  [26, "Secondary Contactor Stuck On Fault"],
  [27, "Contactor Dropout Fault"],
  [28, "Fan Current Low Fault"],
  [29, "Fan Current High Fault"],
  [30, "Aux Batt Under Volt Fault"],
  [31, "Contactor 1 Stuck Open Fault"],
  [32, "Contactor 2 Stuck Open Fault"],
  [33, "Discharge During Charge Fault"],
  [34, "Key Cycle Category Fault"],
  [35, "Service Category Fault"],
  [36, "High Contactor Coil Current Fault"],
  [37, "Cell Voltage Connection Fault (S)"],
  [38, "Extreme Undervoltage Fault (S)"],
  [39, "One Current Sensor Fault"],
  [40, "Both Current Sensors Fault"],
  [41, "Low Current Correlation Fault"],
  [42, "High Current Correlation Fault"],
  [43, "Pack Voltage Sensor Fault"],
  [44, "String Voltage Mismatch Fault"],
  [45, "Aux Batt Under Volt Warning"],
  [46, "Main Contactor Open Timeout Fault"],
  [47, "PTC Heater Fault (S)"],
  [48, "CellV Compare Fault"],
  [49, "ModuleV To CellV Compare Fault"],
  [50, "Low Module Voltage Fault"],
  [51, "No CAN Contactor Request"],
]);

const SERVICE_FAULT_CODES = new Set([19, 24, 25, 38, 39, 43]);
const SERVICE_ERR_REASONS = new Set([19, 23, 35, 37, 38, 47]);
const KEY_CYCLE_FAULT_CODES = new Set([
  1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 18, 20, 21, 23,
  27, 29, 31, 32, 33, 34, 35, 37, 41, 42, 44, 45, 46,
]);

export function decodeContactorCode(code: number): string {
  return CONTACTOR_CONDITIONS.get(code) ?? `Unknown code (${code})`;
}

export function decodeErrReason(code: number): string {
  return HIGHEST_ERR_REASON.get(code) ?? `Unknown code (${code})`;
}

/** Contactor conditions code is a Service Category Fault. */
export function isServiceFault(code: number): boolean {
  return SERVICE_FAULT_CODES.has(code);
}

/** Highest error reason is a Service Category Fault. */
export function isServiceErrReason(code: number): boolean {
  return SERVICE_ERR_REASONS.has(code);
}

/** Either code indicates a Service Category Fault that needs the BMS reset. */
export function needsBmsReset(contactorCode: number | null, errCode: number | null): boolean {
  return (
    (contactorCode !== null && isServiceFault(contactorCode)) ||
    (errCode !== null && isServiceErrReason(errCode))
  );
}

/** Contactor conditions code is a Key Cycle Category Fault (cleared by a key cycle). */
export function isKeyCycleFault(code: number): boolean {
  return KEY_CYCLE_FAULT_CODES.has(code);
}
