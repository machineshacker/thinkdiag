Vehicle CAN Bus Guide
Rev 3.0
EnerDel		03/08/2011
# Overview

This document, in conjunction with the accompanying dbc file,  is intended to allow a user to successfully communicate with and use an EnerDel  battery pack with an EnerDel automotive Battery Management System (BMS).  An overview of the messages contained in the dbc file follows.  A brief description is added for any signal in the message that is critical for operation or is considered noteworthy for any other reason.  (Any signals defined in the dbc file but not presently used in the system are excluded from these lists.)
Note: The battery pack is able to receive regen current in “Drive” mode (Key Run input on).  Therefore for the purposes of testing, the battery pack may be operated in normal or “Drive” mode for both charge and discharge operations.  It is not necessary to use the special “Charge” mode (Charge Wakeup input on).  Special handshaking is required to interface with a charge device for the charge-only mode.  The pack is capable of being fully charged in “Drive” mode.
# Revision History

1.0	RHJ	10/17/2008	Initial Revision.
1.1	RHJ	11/10/2008	Added circuit board under temperature fault codes to
BMS_Contactor_Conditions_Code and BMS_Highest_Err_Reason.
1.2	RHJ	11/23/2008	Changed references to “Discharge” mode to “Drive” mode and added
clarifying comments to the Overview.
Added Minimum Operating Requirements section.
1.3	RHJ	11/26/2008	Added Operational Notes section.
Added suggested transmit values for CAN messages 310 and 311.
Changed “EnerDel Confidential” to red print.
1.4	RHJ	12/15/2008	Added Key Cycle Category and Service Category fault indicators to the
data descriptions in CAN message 610.
Expanded the discussion of CAN message 610 in Operational Notes.
1.5	RHJ	01/28/2009	Added protocol and interface details to the Operational Notes section.
1.6	RHJ	02/17/2009	Revise Highest Error Reason codes.
1.7	RHJ	06/29/2009	Add description of obtaining malfunction code readout using the
CAN special command message 61E.
1.8	RHJ	07/23/2009	Add new Contactor Conditions Codes.
Rename Msg_610 to EDL_Data00.
Remove transmission of auxillary data messages EDL_Data00 –
EDL_Data0C (msg 611 – 61C).
Add transmitted CAN messages 306, 30E, and 30F.
1.9	RHJ	08/19/2009	Add new Contactor Conditions Codes and Highest_Err_Reason codes.
2.0	RHJ	12/11/2009	Correct BMS_State description in Operational Notes.
Remove “Generic” from document name.
2.1	RHJ	01/28/2010	Add broadcast malfunction code messages (active, latched, history).
Update Contactor Conditions Codes.
2.2	RHJ	02/16/2010	Add String Voltage Mismatch malfunction code.
Under Messages Received By BMS, add description of special diagnostic
command message (ID 745), which can be used to clear fault codes.
2.3	RHJ	03/23/2010	Add Highest Err Reason codes for Key Cycle and Service Category Faults.
Add Aux Batt Undervoltage Warning (IN_12V_UV_WARNING)
malfunction code.
2.4	RHJ	03/26/2010	Correct wording under Operational Notes and CAN signal descriptions
to correspond to recent SCRs.
2.5	RHJ	04/16/2010	Add High Contactor Coil Current malfunction code.
Add CAN message EDL_Data01.
2.6	RHJ	04/21/2010	Corrected description of malf code 37.
2.7	RHJ	09/16/2010	Removed outdated references to BMI_SW_Version and
BMI_SW_Revision from CAN message 300.
Correct label for CAN msg 611from EDL_Data00 to EDL_Data01.
Add Cell Voltage Connection malfunction code and conditions code.
Add Extreme Cell Undervoltage malfunction code and conditions code.
Remove faults CONT1_RETRY_FLT and CONT2_RETRY_FLT.
Add Current Sensor Correlation malfunction codes and conditions code.
2.8	RHJ	12/03/2010	Add Pack Voltage Sensor Flt to Highest Err Reason codes.
Add Main Contactor Open Timeout fault code and Highest_Err_Reason.
Add Highest_Err_Reason codes for String Voltage Mismatch Fault and
Aux Batt Under Volt Warning.
Add PTC_HEATER_FLT and associated Contactor Conditions Code and
Highest Err Reason values.
Expand Highest Err Reason field in CAN msg 610 from 5 bits to 7 bits.
Add pack-level malfunction code Pack Temperature AD Fault.
Add malfunction codes REDUNDANT_CELLV_COMPARE_FLT and
MODULEV_TO_CELLV_COMPARE_FLT.
2.9	RHJ	02/08/2011	Add Low Module Voltage Fault, Contactor Conditions Code, and
Highest Err Reason code.
3.0	RHJ	03/08/2011	Add No CAN Contactor Request	Highest Err Reason code (for non-Think
programs).
# Minimum Operating Requirements

AS explained in the overview, the pack does not need to have the Charge Wakeup signal on in order to be charged.  The pack is able to be fully charged and discharged in “Drive” mode (Key Run input on).  Therefore to operate the pack, the following hardware signals must be present:
1.  Aux Batt	12 volts
2.  HW EPO	12 volts
3.  Key Run	12 volts.
In addition, the following CAN considerations must be implemented:
1.  CAN messages 310 and 311 must be received every 200 ms (+/- 50 ms).
(The data in these messages may be all zeros, however signals PCU_TIM_En and PCU_DCDC_En are commonly set to 1 in the vehicle.  The BMS does not use these signals, but the messages must be received in order to determine that a vehicle controller is present.)
2.  The values in signals BMS_Max_DChg_Current (Msg 302) and BMS_Max_Chg_Current (Msg 303) must be obeyed by whatever is controlling the load on the pack.
The rest of the data transmitted by the pack is largely informational.  In the case of operational difficulties, the signals BMS_Contactor_Conditions_Code and BMS_Highest_Err_Reason (Msg EDL_Data00) can be quite useful.  Also, it is recommended to be familiar with the operation of Msg 61E, in case a Service Category Fault must be cleared (See comments under Msg_61E).
# Operational Notes

The standard EnerDel CAN bus operates under the following specifications...
Protocol  CAN 2.0B
500 kbits/second
11-bit identifiers (non-extended)
Tools presently used:  CANalyzer 5.1 and PCAN Explorer 4
On the rising edge of the Key Run wakeup signal, the BMS will power up and go through hardware initialization.  Upon successful initialization, the BMS will send CAN message 300 with BMI_Init_Successful set to True.  This will be the first CAN message sent by the BMS.
If all other conditions to pull in the contactors is optimal, the BMS will wait up to 4 seconds to receive CAN messages 310 and 311, at which time it will perform the contactor energize sequence (including contactor tests, precharge, etc.).  If the BMS does not receive messages 310 and 311 within this time, the BMS will set the BMS_Contactor_Conditions_Code variable (Msg EDL_Data00) to No PCU Data Received (decimal 11) and leave the contactors de-energized until these messages are received.  During operation and after PCU communications has been established, if messages 310 and 311 are lost for 1 second, the BMS will open the contactors and set the same Contactor Conditions Code mentioned above.
When the BMS detects a fault for which it is necessary to open the contactors, it will first zero out the max current variables (BMS_Max_DChg_Current in Msg 302 and BMS_Max_Chg_Current in Msg 303).  The BMS will then wait up to 3 seconds for current to stop.  After 3 seconds, the BMS will proceed to open the contactors, even though current is still present.  It is preferred that the vehicle load controller adheres to the values in the max current limit variables, so that contactors are not opened under load.
The BMS_State variable indicates the operational state of the BMS.  Contactors are open in states 0 and 15.  Contactors are closed in states 1 and 3 (3 is the special charge mode which will probably not be used in most test applications).
The Sys_Highest_Err variable (Msg 304) indicates the severity of a present fault condition.  Flag Sys_Err_General (Msg 302) will be set to True if Sys_Highest_Err contains a value greater than 1.
CAN messages 023 and 263 do not need to be received by the BMS for operation, however message 263 contains data that is used in the special charge-only mode.  Therefore if charge-only mode is used, it is recommended that message 263 be received for best operation.
Variables BMS_Contactor_Conditions_Code and BMS_Highest_Err_Reason (Msg EDL_Data00) give additional information in the case where the contactors can not be pulled in or must be dropped out.  The data descriptions for CAN message EDL_Data00 also detail which of these faults are Key Cycle Category Faults and which are Service Category faults.  A Key Cycle Category fault will hold the contactors off (even after the fault condition is resolved) until the Key Run input is cycled off and back on.  A Service Category fault will hold the contactors off until the Service Category faults are manually cleared (see CAN Msg 61E).
# Messages Received by the BMS

## Msg_023 RCM_Event
- ID: 023
- Received by BMS (not required for operation)
- Periodic Rate:	non-periodic / event driven
Signals:

```
RCM_Fuel_Cutoff		Fuel cutoff / crash detected
RCM_Airbag_Deployed
```

## Msg_263 PCU_Information_0
- ID: 263
- Received by BMS (not required for operation, but recommended if charge-only mode is used)
- Periodic Rate:	500 ms
Signals:

```
PCU_Voltage		(PCU refers to the on-board vehicle Power Control Unit)
Veh_Speed
PCU_Ambient_Temp
Mains_Voltage
Mains_Current		Used for charge-only mode
```

## Msg_310 PCU_Master_Command
- ID: 310
- Received by BMS ( * Required for operation)
- Periodic Rate:	200 ms
Signals:

```
PCU_Charger_En	PCU charger enabled for charge-only mode
PCU_TIM_En		Traction Inverter Module enabled
PCU_DCDC_En		DC / DC Converted enabled
PCU_Fault		PCU fault detected
```

Suggested transmit values (hex):
ID	Data 0	Data1	Data 2
310	00	00	06

## Msg_311 PCU_Vehicle_Charge
- ID: 311
- Received by BMS ( * Required for operation)
- Periodic Rate:	200 ms
Signals:

```
PCU_Avail_Mains_Current	Used for charge-only mode
PCU_Batt_Chg_Req 		Request for charge-only mode

Suggested transmit values (hex):
ID	Data 0	Data1
310	00	00
```

## Msg_61E Pack_Cmd (Reserved_390)
- ID: 61E
-BMS
- Periodic Rate:	non-periodic	(Special command message can be used to clear 
service fault codes)

To clear service fault codes, send the following message (values in hex):
ID	Data 0	Data1	Data 2	Data 3	Data 4	Data 5	Data 6	Data 7
61E	04	11	00	00	00	00	00	00

Upon successful clearing of service faults, the BMS will transmit the following message :
ID	Data 0	Data1	Data 2	Data 3	Data 4	Data 5	Data 6	Data 7
61F	04	11	AA	00	00	00	00	00

This command can also be used to obtain the internal system malfunction codes:

Send msg 61E data: 01 09 00 01 04 00 00 00
Receive msg 61F, last 4 bytes are the Active Malfunction Codes.

Send msg 61E data: 01 09 00 19 04 00 00 00
Receive msg 61F, last 4 bytes are the History Malfunction Codes.

Note: Messages 61E and 61F are not called out in the dbc file, because they are special messages typically only used by a diagnostic tool.

## Msg_745 BMS_Diagnostic 
- ID: 745
- Received by BMS
- Periodic Rate:	non-periodic	(Special diagnostic command)

To clear all fault codes, send the following message (values in hex):
ID	Data 0	Data1	Data 2	Data 3	Data 4	Data 5	Data 6	Data 7
745	03	14	FF	00	xx	xx	xx	xx
(xx bytes are “don’t care” and may be transmitted as 00 or not transmitted)

Upon successful clearing of fault codes, the BMS will transmit the following message :
ID	Data 0	Data1	Data 2	Data 3	Data 4	Data 5	Data 6	Data 7
74D	03	54	FF	00	00	00	00	00

Notes:
Any faults that are presently active may be immediately set again by the BMS diagnostic executive.
Messages 745 and 74D are not called out in the dbc file, because they are special messages typically only used by a diagnostic tool.


# Messages Transmitted by the BMS

## Msg_300 BMS_Startup
- ID: 300
- Transmitted by BMS
- Periodic Rate:	1 sec
Signals:

```
BMI_SW_ID1
BMI_SW_ID2
BMI_SW_ID3
BMI_Init_Successful	True if BMS initialization was successful, else False
BMI_HW_Version
```

## Msg_301 BMS_System_Data_0
- ID: 301
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
BMS_DOD 	Depth Of Discharge
BMS_Voltage
BMS_Current
BMS_Mean_Temp
```

## Msg_302 BMS_System_Data_1
- ID: 302
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
BMS_Max_DChg_Current	Maximum allowable current available for discharge
BMS_Min_DChg_Voltage 	Minimum allowable pack voltage for discharge
Sys_Iso_Err			Isolation error detected
Sys_Err_General		General error condition exists in the pack
```

## Msg_303 BMS_System_Data_2
- ID: 303
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
Sys_Chg_Wait_Temp
Sys_Fan_Active
Sys_EPO_Emerg		Loss of Emergency Power Off signal detected
Sys_Crash			Crash notification received (message 023)
Sys_Mains_AC_Detected
Sys_DCDC_En
Sys_DChg_En			The battey is ready to supply current
Sys_Regen_Brake_En		The battery is able to receive regen current
Sys_Chg_En			(Not used)
BMS_Max_Chg_Current		Maximum allowable current available for charge or regen
BMS_Max_Chg_Voltage		Maximum allowable pack voltage for charge or regen
```

## Msg_304 BMS_System_Data_3
- ID: 304
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
Sys_AC_Htr_relay_En
Sys_Many_Failed_Cells
BMS_Temp_Min
BMS_Temp_Max
Sys_EOC
Sys_Highest_Err	0	No error
1	Reserved
2	Continue to operate but power may be limited
3	Allow operation for a limited time or until next Key off
4	Disallow operation immediately
BMS_Max_Genr_Voltage
```

## Msg_305 BMS_System_Data_4
- ID: 305
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
BMS_State
Sys_Chg_Overcurrent
Sys_Chg_Overvoltage
Sys_No_Chg_Current
Sys_Cont_Chg_En	(BatteryChargeEN) The battery is ready to handshake with a charger
Sys_Ext_Iso_Err		External isolation error
Sys_Int_Iso_Err		Internal isolation error
BMS_State		0		Idle / Contactors open
1		Drive / Discharge
3		Charge-only
15		Fault state
BMS_Charger_PWM
```

## Msg_306 BMS_System_Data_5
- ID: 306
- Transmitted by BMS
- Periodic Rate:	1 sec
Signals:

```
Equivalent_Internal_Resistance
Relative_Energy_Content
Battery_Linear_Age
```

## Msg_30E BMS_SerialNumber_1
- ID: 30E
- Transmitted by BMS
- Periodic Rate:	30 sec
Signals:

```
BMS_Serial_Number_Bytes_1_8
```

## Msg_30F BMS_SerialNumber_2
- ID: 30F
- Transmitted by BMS
- Periodic Rate:	30 sec
Signals:

```
BMS_Serial_Number_Bytes_9_16
```

## Msg_610 EDL_Data00 (BMS)
- ID: 610
- Transmitted by BMS
- Periodic Rate:	200 ms

Signals:
```
Min_CV					Min cell voltage
Max_CV				Max cell voltage
Max_Pack_Temp			Max pack temperature
Min_Pack_Temp			Min pack temperature
Remote_Comm_Fault
All_Bal_Res_Off
All_Bal_Res_On
Remote_Comm_Fault
BMS_Contactor_Conditions_Code		(Present Status, Decimal values)
Designators (S) = Service Category Fault
(K) = Key Cycle Catagory Fault
0	Conditions OK
1	Loss Of Emergency Power Off Signal		(K)
2	All Internal Slave Data Not Received
3	Cell Over Voltage				(K)
4	Cell Under Voltage				(K)
5	Pack Over Current				(K)
6	Pack Over Temperature				(K)
7	Pack Under Temperature			(K)
8	Circuit Board Over Temperature			(K)
9	PreCharge Retry Fault				(K)
10	PreCharge Short Circuit Fault			(K)
11	No PCU Data Received (Messages 310 and 311)	(K)
12	Airbag Deployed				(K)
13	Fuel Cutoff (Crash Event Notification) 		(K)
14	PCU Fault
15	Isolation Fault With Contactors On		(K)
16	Isolation Fault With Contactors Off		(K)
17	Low Voltage Pack Recover Mode
18	Key Cycle Category Fault	(Contactors locked out til next key cycle)
19	Service Category Fault		(Contactors locked out til service faults codes cleared)
20	Circuit Board Under Temperature		(K)
21	Powerup Self Test Fail				(K)
22	No CAN Contactor Request			(Not used for A306)
23	 Secondary_ContB_Or_FuseB Fault		(K)
24	 Contactor 1 Stuck On Fault			(S)
25	 Contactor 2 Stuck On Fault			(S)
26	 Fuel Cell Iso Fault				(Not used for A306)
27	Secondary Contactor Stuck On Fault		(K)
28	Latched Contactor Fault				(Not used for A306)
29	Contactor  1 Dropout Fault			(K)
30	Contactors Engaged During Shutdown		(Not used for A306)
31	Contactor 2 Dropout Fault			(K)
32	Contactor 1 Stuck Open Fault			(K)
33	Contactor 2 Stuck Open Fault			(K)
34	Secondary ContB Or FuseB Fault			(K)
35	Pack Overcurrent Regulation Fault		(K)
36	Aux Batt Undervoltage Fault
37	Discharge During Charge Fault			(K)
38	Cell Voltage Connection Fault			(S)
39	Extreme Cell Undervoltage Fault		(S)
40	Both Current Sensors AD Fault
41	Low Current Correlation Fault			(K)
42	High Current Correlation Fault			(K)
43	PTC Heater Fault				(S)
44	CellV Compare Fault				(K)
45	ModuleV To CellV Compare Fault		(K)
46	Low Module Voltage Fault			(K)

BMS_Highest_Err_Reason			(Most recently detected error, Decimal values)
Designators (S) = Service Category Fault
0	No Error
1	PCU Fault
2	No Charge Current
3	Circuit Board Tempertaure Warning
4	Current Limit On Low Temperature
5	Current Limit On High Temperature
6	Extenal Isolation Fault
7	Internal Isolation Fault
8	Fuel Cutoff (Crash Event Notification)
9	Airbag Deployed
10	No PCU Data Received (Messages 310 and 311)
11	PreCharge Short Circuit Fault
12	PreCharge Retry Fault
13	Circuit Board Over Temperature Fault
14	Pack Under Temperature Fault
15	Pack Over Temperature Fault
16	Pack Over Current Fault
17	Cell Under Voltage Fault
18	Cell Over Voltage Fault
19	Contactor 2 Stuck On Fault			(S)
20	Secondary Contactor Open Fault
21	Loss Of Emergency Power Off Signal
22	Circuit Board Under Temperature Fault
23	Contactor 1 Stuck On Fault			(S)
24	Slave Data Not Received Fault
25	Powerup Self Test Fault
26	Secondary Contactor Stuck On Fault
27	Contactor Dropout Fault
28	Fan Current Low Fault
29	Fan Current High Fault
30	Aux Batt Under Volt Fault
31	Contactor 1 Stuck Open Fault
32	Contactor 2 Stuck Open Fault
33	Discharge During Charge Fault
34	Key Cycle Category Fault
35	Service Category Fault
36	High Contactor Coil Current Fault
37	Cell Voltage Connection Fault			(S)
38	Extreme Undervoltage Fault			(S)
39	One Current Sensor Fault
40	Both Current Sensors Fault
41	Low Current Correlation Fault
42	High Current Correlation Fault
43	Pack Voltage Sensor Fault
44	String Voltage Mismatch Fault
45	Aux Batt Under Volt Warning
46	Main Contactor Open Timeout Fault
47	PTC Heater Fault				(S)
48	CellV Compare Fault
49	ModuleV To CellV Compare Fault
50	Low Module Voltage Fault
51	No CAN Contactor Request			(Not used for A306)
```

## Msg_611 EDL_Data01
- ID: 611
- Transmitted by BMS
- Periodic Rate:	200 ms
Signals:

```
Avg_CV				Average cell voltage
Delta_CV			Delta between min and max cell voltage
Cell_VSOC			SOC based on cell terminal voltage (used for current limits)
Pack_SOC			Original pack SOC calculated value
Pack_SOC1			New SOC value based on average cell voltage
Pack_SOC2			New SOC value adjusted for min and max cell voltage
```


## Msg_721 EDL_Active_Fault_Data
- ID: 721
- Transmitted by BMS
- Periodic Rate:	1 second 

```
Malf #	Name				Description
Byte 0
Bit 0	0	BUS_VOLT_AD_FLT		Bus voltage A/D fault
Bit 1	1	PACK_VOLT_AD_FLT		Pack voltage A/D fault
Bit 2	2	PACK_CUR_B_HI_AD_FLT	Pack current B hi A/D fault
Bit 3	3	PACK_CUR_B_LO_AD_FLT	Pack current B lo A/D fault
Bit 4	4	PACK_CUR_A_HI_AD_FLT	Pack current A hi A/D fault
Bit 5	5	PACK_CUR_A_LO_AD_FLT	Pack current A lo A/D fault
Bit 6	6	BD_UNDER_TEMP_FLT		Circuit board under temperature fault
Bit 7	7	SEC_STUCK_ON_FLT		A secondary contactor is stuck closed
Byte 1
Bit 0	8	INT_ISO_FLT			Internal isolation fault
Bit 1	9	EXT_ISO_FLT			External (or internal) isolation fault
Bit 2	10	SEC_CONTA_OPEN_FLT		Secondary contactor A or fuse A fault
Bit 3	11	CONT_PCHG_SHORT_FLT	Short circuit detected at precharge
Bit 4	12	CONT1_DROPOUT_2ND_FLT	Contactor 1 dropout second fault
Bit 5	13	CONT1_DROPOUT_1ST_FLT	Contactor 1 dropout first fault
Bit 6	14	CONT_PCHG_RETRY_FLT	Max number of precharge retries exceeded
Bit 7	15	CONT_PCHG_FLT		Contactor precharge timeout fault
Byte 2
Bit 0	16	REDUNDANT_CELLV_COMPARE_FLT Redundant cell V comparison fault
Bit 1	17	CONT2_STUCK_ON_FLT		Contactor 2 detected stuck closed
Bit 2	18	NO_CHARGE_CUR_FLT		No charge current fault
Bit 3	19	BD_OVER_TEMP_FLT		Circuit board over temperature fault
Bit 4	20	UNDER_TEMP_FLT		Pack under (low) temperature fault
Bit 5	21	OVER_TEMP_FLT		Pack over temperature fault
Bit 6	22	FAN_CUR_LO_FLT		Fan current low (open) fault
Bit 7	23	FAN_CUR_HI_FLT		Fan current high fault
Byte 3
Bit 0	24	MODULEV_TO_CELLV_COMPARE_FLT Module V to cell V comparison fault
Bit 1	25	CONT1_STUCK_ON_FLT		Contactor 1 detected stuck closed
Bit 2	26	UNDER_VOLT_FLT_B		Cell under voltage fault string B
Bit 3	27	UNDER_VOLT_FLT_A		Cell under voltage fault string A
Bit 4	28	OVER_VOLT_FLT_B		Cell over voltage fault string B
Bit 5	29	OVER_VOLT_FLT_A		Cell over voltage fault string A
Bit 6	30	OVER_CURRENT_FLT		Pack over current fault
Bit 7	31	SPI_FLT				SPI transmit / receive timeout fault
Byte 4
Bit 0	32	CONT2_DROPOUT_2ND_FLT	Contactor 2 dropout second fault
Bit 1	33	CONT2_DROPOUT_1ST_FLT	Contactor 2 dropout first fault
Bit 2	34	CONT1_STUCK_OPEN_FLT	Contactor 1 detected stuck open
Bit 3	35	CONT2_STUCK_OPEN_FLT	Contactor 2 detected stuck open
Bit 4	36	SEC_CONTB_OPEN_FLT		Secondary contactor B or fuse B fault
Bit 5	37	NO_PCU_DATA_FLT		No PCU data received fault
Bit 6	38	OVER_CURRENT_REG_FLT	Pack over current regulation fault
Bit 7	39	IN_12V_UNDER_VOLT_FLT	12V input under voltage fault
Byte 5
Bit 0	40	LO_DCHG_DURING_CHG_FLT	Low level discharge during charge fault
Bit 1	41	HI_DCHG_DURING_CHG_FLT	High level discharge during charge fault
Bit 2	42	SLAVE_COMM_FLT		Internal slave data not received fault
Bit 3	43	STRING_V_MISMATCH_FLT	String voltages have excessive disperity
Bit 4	44	IN_12V_UV_WARNING		12V input under voltage warning
BIT5	45	HI_CONT_COIL_CUR_FLT	High contactor coil current fault
Bit 6	46	CV_CONNECTION_FLT		Cell voltage connection fault
Bit 7	47	EXTREME_UNDER_VOLT_FLT	Extreme cell undervoltage fault
Byte 6
Bit 0	48	LO_CUR_CORRELATION_FLT	Low current sensor correlation fault
Bit 1	49	HI_CUR_CORRELATION_FLT	High current sensor correlation fault
Bit 2	50	MAIN_CONT_OPEN_TIMEOUT	Main contactor open timeout fault
Bit 3	51	PTC_HEATER_FLT		PTC heater fault
Bit 4	52	PACK_TEMPERATURE_AD_FLT	Pack temperature AD fault
Bit 5	53	LOW_MODULE_V_FLT		Low module voltage fault
Bit 6						(Not used)
Bit 7						(Not used)
Byte 7
Bit 0						(Not used)
Bit 1						(Not used)
Bit 2						(Not used)
Bit 3						(Not used)
Bit 4						(Not used)
Bit 5						(Not used)
Bit 6						(Not used)
Bit 7						(Not used)
```

## Msg_722 EDL_Latched_Fault_Data
ID: 722
Transmitted by BMS
Periodic Rate:	1 second

```
Malf #	Name				Description
Byte 0
Bit 0	0	BUS_VOLT_AD_FLT		Bus voltage A/D fault
Bit 1	1	PACK_VOLT_AD_FLT		Pack voltage A/D fault
Bit 2	2	PACK_CUR_B_HI_AD_FLT	Pack current B hi A/D fault
Bit 3	3	PACK_CUR_B_LO_AD_FLT	Pack current B lo A/D fault
Bit 4	4	PACK_CUR_A_HI_AD_FLT	Pack current A hi A/D fault
Bit 5	5	PACK_CUR_A_LO_AD_FLT	Pack current A lo A/D fault
Bit 6	6	BD_UNDER_TEMP_FLT		Circuit board under temperature fault
Bit 7	7	SEC_STUCK_ON_FLT		A secondary contactor is stuck closed
Byte 1
Bit 0	8	INT_ISO_FLT			Internal isolation fault
Bit 1	9	EXT_ISO_FLT			External (or internal) isolation fault
Bit 2	10	SEC_CONTA_OPEN_FLT		Secondary contactor A or fuse A fault
Bit 3	11	CONT_PCHG_SHORT_FLT	Short circuit detected at precharge
Bit 4	12	CONT1_DROPOUT_2ND_FLT	Contactor 1 dropout second fault
Bit 5	13	CONT1_DROPOUT_1ST_FLT	Contactor 1 dropout first fault
Bit 6	14	CONT_PCHG_RETRY_FLT	Max number of precharge retries exceeded
Bit 7	15	CONT_PCHG_FLT		Contactor precharge timeout fault
Byte 2
Bit 0	16	REDUNDANT_CELLV_COMPARE_FLT Redundant cell V comparison fault
Bit 1	17	CONT2_STUCK_ON_FLT		Contactor 2 detected stuck closed
Bit 2	18	NO_CHARGE_CUR_FLT		No charge current fault
Bit 3	19	BD_OVER_TEMP_FLT		Circuit board over temperature fault
Bit 4	20	UNDER_TEMP_FLT		Pack under (low) temperature fault
Bit 5	21	OVER_TEMP_FLT		Pack over temperature fault
Bit 6	22	FAN_CUR_LO_FLT		Fan current low (open) fault
Bit 7	23	FAN_CUR_HI_FLT		Fan current high fault
Byte 3
Bit 0	24	MODULEV_TO_CELLV_COMPARE_FLT Module V to cell V comparison fault
Bit 1	25	CONT1_STUCK_ON_FLT		Contactor 1 detected stuck closed
Bit 2	26	UNDER_VOLT_FLT_B		Cell under voltage fault string B
Bit 3	27	UNDER_VOLT_FLT_A		Cell under voltage fault string A
Bit 4	28	OVER_VOLT_FLT_B		Cell over voltage fault string B
Bit 5	29	OVER_VOLT_FLT_A		Cell over voltage fault string A
Bit 6	30	OVER_CURRENT_FLT		Pack over current fault
Bit 7	31	SPI_FLT				SPI transmit / receive timeout fault
Byte 4
Bit 0	32	CONT2_DROPOUT_2ND_FLT	Contactor 2 dropout second fault
Bit 1	33	CONT2_DROPOUT_1ST_FLT	Contactor 2 dropout first fault
Bit 2	34	CONT1_STUCK_OPEN_FLT	Contactor 1 detected stuck open
Bit 3	35	CONT2_STUCK_OPEN_FLT	Contactor 2 detected stuck open
Bit 4	36	SEC_CONTB_OPEN_FLT		Secondary contactor B or fuse B fault
Bit 5	37	NO_PCU_DATA_FLT		No PCU data received fault
Bit 6	38	OVER_CURRENT_REG_FLT	Pack over current regulation fault
Bit 7	39	IN_12V_UNDER_VOLT_FLT	12V input under voltage fault
Byte 5
Bit 0	40	LO_DCHG_DURING_CHG_FLT	Low level discharge during charge fault
Bit 1	41	HI_DCHG_DURING_CHG_FLT	High level discharge during charge fault
Bit 2	42	SLAVE_COMM_FLT		Internal slave data not received fault
Bit 3	43	STRING_V_MISMATCH_FLT	String voltages have excessive disperity
Bit 4	44	IN_12V_UV_WARNING		12V input under voltage warning
BIT5	45	HI_CONT_COIL_CUR_FLT	High contactor coil current fault
Bit 6	46	CV_CONNECTION_FLT		Cell voltage connection fault
Bit 7	47	EXTREME_UNDER_VOLT_FLT	Extreme cell undervoltage fault
Byte 6
Bit 0	48	LO_CUR_CORRELATION_FLT	Low current sensor correlation fault
Bit 1	49	HI_CUR_CORRELATION_FLT	High current sensor correlation fault
Bit 2	50	MAIN_CONT_OPEN_TIMEOUT	Main contactor open timeout fault
Bit 3	51	PTC_HEATER_FLT		PTC heater fault
Bit 4	52	PACK_TEMPERATURE_AD_FLT	Pack temperature AD fault
Bit 5	53	LOW_MODULE_V_FLT		Low module voltage fault
Bit 6						(Not used)
Bit 7						(Not used)
Byte 7
Bit 0						(Not used)
Bit 1						(Not used)
Bit 2						(Not used)
Bit 3						(Not used)
Bit 4						(Not used)
Bit 5						(Not used)
Bit 6						(Not used)
Bit 7						(Not used)
```
## Msg_723 EDL_History_Fault_Data
ID: 723
Transmitted by BMS
Periodic Rate:	1 second

```
Malf #	Name				Description
Byte 0
Bit 0	0	BUS_VOLT_AD_FLT		Bus voltage A/D fault
Bit 1	1	PACK_VOLT_AD_FLT		Pack voltage A/D fault
Bit 2	2	PACK_CUR_B_HI_AD_FLT	Pack current B hi A/D fault
Bit 3	3	PACK_CUR_B_LO_AD_FLT	Pack current B lo A/D fault
Bit 4	4	PACK_CUR_A_HI_AD_FLT	Pack current A hi A/D fault
Bit 5	5	PACK_CUR_A_LO_AD_FLT	Pack current A lo A/D fault
Bit 6	6	BD_UNDER_TEMP_FLT		Circuit board under temperature fault
Bit 7	7	SEC_STUCK_ON_FLT		A secondary contactor is stuck closed
Byte 1
Bit 0	8	INT_ISO_FLT			Internal isolation fault
Bit 1	9	EXT_ISO_FLT			External (or internal) isolation fault
Bit 2	10	SEC_CONTA_OPEN_FLT		Secondary contactor A or fuse A fault
Bit 3	11	CONT_PCHG_SHORT_FLT	Short circuit detected at precharge
Bit 4	12	CONT1_DROPOUT_2ND_FLT	Contactor 1 dropout second fault
Bit 5	13	CONT1_DROPOUT_1ST_FLT	Contactor 1 dropout first fault
Bit 6	14	CONT_PCHG_RETRY_FLT	Max number of precharge retries exceeded
Bit 7	15	CONT_PCHG_FLT		Contactor precharge timeout fault
Byte 2
Bit 0	16	REDUNDANT_CELLV_COMPARE_FLT Redundant cell V comparison fault
Bit 1	17	CONT2_STUCK_ON_FLT		Contactor 2 detected stuck closed
Bit 2	18	NO_CHARGE_CUR_FLT		No charge current fault
Bit 3	19	BD_OVER_TEMP_FLT		Circuit board over temperature fault
Bit 4	20	UNDER_TEMP_FLT		Pack under (low) temperature fault
Bit 5	21	OVER_TEMP_FLT		Pack over temperature fault
Bit 6	22	FAN_CUR_LO_FLT		Fan current low (open) fault
Bit 7	23	FAN_CUR_HI_FLT		Fan current high fault
Byte 3
Bit 0	24	MODULEV_TO_CELLV_COMPARE_FLT Module V to cell V comparison fault
Bit 1	25	CONT1_STUCK_ON_FLT		Contactor 1 detected stuck closed
Bit 2	26	UNDER_VOLT_FLT_B		Cell under voltage fault string B
Bit 3	27	UNDER_VOLT_FLT_A		Cell under voltage fault string A
Bit 4	28	OVER_VOLT_FLT_B		Cell over voltage fault string B
Bit 5	29	OVER_VOLT_FLT_A		Cell over voltage fault string A
Bit 6	30	OVER_CURRENT_FLT		Pack over current fault
Bit 7	31	SPI_FLT				SPI transmit / receive timeout fault
Byte 4
Bit 0	32	CONT2_DROPOUT_2ND_FLT	Contactor 2 dropout second fault
Bit 1	33	CONT2_DROPOUT_1ST_FLT	Contactor 2 dropout first fault
Bit 2	34	CONT1_STUCK_OPEN_FLT	Contactor 1 detected stuck open
Bit 3	35	CONT2_STUCK_OPEN_FLT	Contactor 2 detected stuck open
Bit 4	36	SEC_CONTB_OPEN_FLT		Secondary contactor B or fuse B fault
Bit 5	37	NO_PCU_DATA_FLT		No PCU data received fault
Bit 6	38	OVER_CURRENT_REG_FLT	Pack over current regulation fault
Bit 7	39	IN_12V_UNDER_VOLT_FLT	12V input under voltage fault
Byte 5
Bit 0	40	LO_DCHG_DURING_CHG_FLT	Low level discharge during charge fault
Bit 1	41	HI_DCHG_DURING_CHG_FLT	High level discharge during charge fault
Bit 2	42	SLAVE_COMM_FLT		Internal slave data not received fault
Bit 3	43	STRING_V_MISMATCH_FLT	String voltages have excessive disperity
Bit 4	44	IN_12V_UV_WARNING		12V input under voltage warning
BIT5	45	HI_CONT_COIL_CUR_FLT	High contactor coil current fault
Bit 6	46	CV_CONNECTION_FLT		Cell voltage connection fault
Bit 7	47	EXTREME_UNDER_VOLT_FLT	Extreme cell undervoltage fault
Byte 6
Bit 0	48	LO_CUR_CORRELATION_FLT	Low current sensor correlation fault
Bit 1	49	HI_CUR_CORRELATION_FLT	High current sensor correlation fault
Bit 2	50	MAIN_CONT_OPEN_TIMEOUT	Main contactor open timeout fault
Bit 3	51	PTC_HEATER_FLT		PTC heater fault
Bit 4	52	PACK_TEMPERATURE_AD_FLT	Pack temperature AD fault
Bit 5	53	LOW_MODULE_V_FLT		Low module voltage fault
Bit 6						(Not used)
Bit 7						(Not used)
Byte 7
Bit 0						(Not used)
Bit 1						(Not used)
Bit 2						(Not used)
Bit 3						(Not used)
Bit 4						(Not used)
Bit 5						(Not used)
Bit 6						(Not used)
Bit 7						(Not used)
```