# Ford Think City CDCM

CDCM R2.1 board
PIC18F4580 MCU (label: CDCM 0.8.5) - dump in cdcm.hex
MCP2515-I/ST CAN controller
MCZ33879AEK
25LC640 64kbit EEPROM

Engineering documentation and files: \\ZERO\storage\project\Ford Think\Think-Docs

Vehicle works when CDCM module is disconnected from CAN bus.

When CDCM connected the active errors are (Source, Signal, Value)
- EDL_Data00, Remote_Comm_Fault, 1
- CDCM_Error, PTCHVMissing, 1
- EDL_Data00, BMS_Contactor_Conditions_Code, 43 - PTC Heater Fault (5)
- EDL_Data00, BMS_Highest_Err_Reason, 5 - Current Limit On High Temperature
- CDCM_PTC, PTC_FuelCutOff, Terminate Fuel
