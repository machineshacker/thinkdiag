"""Human-readable lookup tables for BMS status codes from EDL_Data00 (0x610).

Values sourced from Vehicle_CAN_Bus_Guide_V3.0, sections on
BMS_Contactor_Conditions_Code and BMS_Highest_Err_Reason.
"""

# BMS_Contactor_Conditions_Code  (decimal value -> description)
# Designators: (S) = Service Category Fault, (K) = Key Cycle Category Fault
CONTACTOR_CONDITIONS: dict[int, str] = {
    0: "Conditions OK",
    1: "Loss Of Emergency Power Off Signal (K)",
    2: "All Internal Slave Data Not Received",
    3: "Cell Over Voltage (K)",
    4: "Cell Under Voltage (K)",
    5: "Pack Over Current (K)",
    6: "Pack Over Temperature (K)",
    7: "Pack Under Temperature (K)",
    8: "Circuit Board Over Temperature (K)",
    9: "PreCharge Retry Fault (K)",
    10: "PreCharge Short Circuit Fault (K)",
    11: "No PCU Data Received (Messages 310 and 311) (K)",
    12: "Airbag Deployed (K)",
    13: "Fuel Cutoff (Crash Event Notification) (K)",
    14: "PCU Fault",
    15: "Isolation Fault With Contactors On (K)",
    16: "Isolation Fault With Contactors Off (K)",
    17: "Low Voltage Pack Recover Mode",
    18: "Key Cycle Category Fault",
    19: "Service Category Fault",
    20: "Circuit Board Under Temperature (K)",
    21: "Powerup Self Test Fail (K)",
    22: "No CAN Contactor Request",
    23: "Secondary_ContB_Or_FuseB Fault (K)",
    24: "Contactor 1 Stuck On Fault (S)",
    25: "Contactor 2 Stuck On Fault (S)",
    26: "Fuel Cell Iso Fault",
    27: "Secondary Contactor Stuck On Fault (K)",
    28: "Latched Contactor Fault",
    29: "Contactor 1 Dropout Fault (K)",
    30: "Contactors Engaged During Shutdown",
    31: "Contactor 2 Dropout Fault (K)",
    32: "Contactor 1 Stuck Open Fault (K)",
    33: "Contactor 2 Stuck Open Fault (K)",
    34: "Secondary ContB Or FuseB Fault (K)",
    35: "Pack Overcurrent Regulation Fault (K)",
    36: "Aux Batt Undervoltage Fault",
    37: "Discharge During Charge Fault (K)",
    38: "Cell Voltage Connection Fault (S)",
    39: "Extreme Cell Undervoltage Fault (S)",
    40: "Both Current Sensors AD Fault",
    41: "Low Current Correlation Fault (K)",
    42: "High Current Correlation Fault (K)",
    43: "PTC Heater Fault (S)",
    44: "CellV Compare Fault (K)",
    45: "ModuleV To CellV Compare Fault (K)",
    46: "Low Module Voltage Fault (K)",
}

# BMS_Highest_Err_Reason  (decimal value -> description)
HIGHEST_ERR_REASON: dict[int, str] = {
    0: "No Error",
    1: "PCU Fault",
    2: "No Charge Current",
    3: "Circuit Board Temperature Warning",
    4: "Current Limit On Low Temperature",
    5: "Current Limit On High Temperature",
    6: "External Isolation Fault",
    7: "Internal Isolation Fault",
    8: "Fuel Cutoff (Crash Event Notification)",
    9: "Airbag Deployed",
    10: "No PCU Data Received (Messages 310 and 311)",
    11: "PreCharge Short Circuit Fault",
    12: "PreCharge Retry Fault",
    13: "Circuit Board Over Temperature Fault",
    14: "Pack Under Temperature Fault",
    15: "Pack Over Temperature Fault",
    16: "Pack Over Current Fault",
    17: "Cell Under Voltage Fault",
    18: "Cell Over Voltage Fault",
    19: "Contactor 2 Stuck On Fault (S)",
    20: "Secondary Contactor Open Fault",
    21: "Loss Of Emergency Power Off Signal",
    22: "Circuit Board Under Temperature Fault",
    23: "Contactor 1 Stuck On Fault (S)",
    24: "Slave Data Not Received Fault",
    25: "Powerup Self Test Fault",
    26: "Secondary Contactor Stuck On Fault",
    27: "Contactor Dropout Fault",
    28: "Fan Current Low Fault",
    29: "Fan Current High Fault",
    30: "Aux Batt Under Volt Fault",
    31: "Contactor 1 Stuck Open Fault",
    32: "Contactor 2 Stuck Open Fault",
    33: "Discharge During Charge Fault",
    34: "Key Cycle Category Fault",
    35: "Service Category Fault",
    36: "High Contactor Coil Current Fault",
    37: "Cell Voltage Connection Fault (S)",
    38: "Extreme Undervoltage Fault (S)",
    39: "One Current Sensor Fault",
    40: "Both Current Sensors Fault",
    41: "Low Current Correlation Fault",
    42: "High Current Correlation Fault",
    43: "Pack Voltage Sensor Fault",
    44: "String Voltage Mismatch Fault",
    45: "Aux Batt Under Volt Warning",
    46: "Main Contactor Open Timeout Fault",
    47: "PTC Heater Fault (S)",
    48: "CellV Compare Fault",
    49: "ModuleV To CellV Compare Fault",
    50: "Low Module Voltage Fault",
    51: "No CAN Contactor Request",
}

# EDL_Data00 frame ID
EDL_DATA00_ID = 0x610


def decode_contactor_code(value: int | float) -> str:
    """Return human-readable description for a BMS_Contactor_Conditions_Code value."""
    code = int(value)
    return CONTACTOR_CONDITIONS.get(code, f"Unknown code ({code})")


def decode_err_reason(value: int | float) -> str:
    """Return human-readable description for a BMS_Highest_Err_Reason value."""
    code = int(value)
    return HIGHEST_ERR_REASON.get(code, f"Unknown code ({code})")


def is_service_fault(code: int) -> bool:
    """Return True if the contactor conditions code is a Service Category Fault."""
    return code in {19, 24, 25, 38, 39, 43}


def is_service_err_reason(code: int) -> bool:
    """Return True if the highest error reason is a Service Category Fault."""
    return code in {19, 23, 35, 37, 38, 47}


def needs_bms_reset(contactor_code: int | None, err_code: int | None) -> bool:
    """Return True if either code indicates a Service Category Fault requiring BMS reset."""
    if contactor_code is not None and is_service_fault(contactor_code):
        return True
    if err_code is not None and is_service_err_reason(err_code):
        return True
    return False


def is_key_cycle_fault(code: int) -> bool:
    """Return True if the contactor conditions code is a Key Cycle Category Fault."""
    return code in {
        1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 18, 20, 21, 23,
        27, 29, 31, 32, 33, 34, 35, 37, 41, 42, 44, 45, 46,
    }
