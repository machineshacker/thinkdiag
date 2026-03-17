# TH!NK A306 Remote Lithium Energy Controller (RLEC) CAN Programmers Guide

TH!NK North America, May 2013

---

## 1 Introduction

### 1.1 Purpose

This document defines the CAN interface to a Remote Lithium Energy Controller (RLEC). The RLEC is the controller for a Think A306 battery module. It provides guidelines for programming the CAN interface to perform real-time control and monitoring of the battery module. It also provides information on interpretation of battery module faults reported by the RLEC to aid in battery module troubleshooting and diagnostics.

### 1.2 Scope

This document is applicable to RLECs used in the EnerDel Li-Ion battery pack modules for the Think city A306 electric vehicle (Model PE700-393 Vigor+ Battery Pack).

### 1.3 Reference Documents

| Document | Doc. # | Rev. | Date | Issued By |
| --- | --- | --- | --- | --- |
| PE700-393 Vigor+ Battery Pack Data Sheet | N/A | N/A | 2012 | EnerDel |
| Think A306 Battery Pack Application Manual | N/A | N/A | May, 2013 | Think North America |

### 1.4 Acronyms and Terms

#### 1.4.1 Acronyms

| Acronym | Definition |
| --- | --- |
| Ah | Ampere-hour |
| A/D | Analog-to-Digital |
| BOL | Beginning Of Life |
| BMS | Battery Management System |
| C | Celsius |
| C/3 | C/3 Charge or Discharge Rate |
| CAN | Controller Area Network |
| EEPROM | Electronically Erasable Programmable Read Only Memory |
| ID | Identification |
| kWh | Kilowatt-Hours |
| LSB | Least Significant Bit |
| MLEC | Master Lithium Energy Controller |
| MSB | Most Significant Bit |
| MSBit | Most Significant Bit |
| MSByte | Most Significant Byte |
| msec | Milliseconds |
| mV | Millivolts |
| NMC | Nickel Metal Cobalt Oxide |
| N/A | Not Applicable |
| P | Parallel |
| RLEC | Remote Lithium Energy Controller |
| Rx | Receive |
| S | Series |
| SOC | State of Charge |
| TBD | To Be Determined |
| Tx | Transmit |
| V | Volt |

#### 1.4.2 Terms

##### 1.4.2.1 Master Lithium Energy Controller (MLEC)

The Think A306 battery management system (BMS) consists of a Master Lithium Energy Controller (MLEC) and 16 RLECs, one for each battery module. The MLEC is responsible for overall control of the battery pack and communicates with the RLECs via an internal CAN bus. See the *Think A306 Battery Pack Application Manual* for a detailed description of the MLEC.

##### 1.4.2.2 Active Fault

An active fault is defined as a fault which is currently detected by the BMS. Although the RLEC can detect certain kinds of faults directly, additional filtering is often performed by the MLEC. See the *Think A306 Battery Pack Application Manual* for a detailed description of MLEC fault detection algorithms.

---

## 2 RLEC Overview

### 2.1 Description

The RLEC is a controller for an individual battery module. The RLEC monitors 12 cell voltages and temperatures for a 12S2P battery module, i.e. a battery module configured as 12 cells in series x 2 cells in parallel. The RLEC continuously performs cell voltage balancing based on upper and lower cell voltage balancing limits sent by the MLEC. The RLEC also monitors battery module voltage, RLEC board temperature and RLEC operational status. The RLEC communicates with the MLEC via a CAN bus interface where the MLEC acts as a "master node" sending commands and requests to the RLECs which act as "slave nodes" responding to the commands and data requests from the MLEC. The MLEC transmits broadcast messages which are received by all RLECs and RLEC-specific messages addressed to individual RLECs. Note that the RLEC ID for each RLEC is programmed in RLEC EEPROM. Valid RLEC IDs are 0 -- 15 and each RLEC ID in a battery pack must be unique, i.e. the MLEC can address a maximum of 16 RLECs in a battery pack. There is not necessarily any correlation between the RLEC ID and the physical location of the RLEC in a pack.

### 2.2 Theory of Operation

The RLEC receives 12V bias power from the MLEC. The RLEC automatically powers up when 12V power is applied. During power up, the RLEC performs hardware and software initialization and reads its pre-programmed RLEC ID from EEPROM. (Note that the RLEC DIP switch settings that were previously used for setting the RLEC ID are now ignored by the RLEC software.) The RLEC then enters its normal operating mode regardless of whether the MLEC has established CAN communications with the RLEC.

During operation, the RLEC continuously reads cell voltages and temperatures from the battery module in a round-robin sequence where all cell voltages and temperatures are read every 100 msec. The RLEC reads the battery module voltage as the voltage across cell voltages 1 -- 12. Within a battery module, cells are numbered sequentially where the low side of cell 1 is the negative terminal of the battery module, cell 2 is adjacent to cell 1, cell 3 is adjacent to cell 2, etc. and the high side of cell 12 is the positive terminal of the battery module. Likewise, cell temperatures are numbered sequentially where cell temperature *n* is associated with cell voltage *n*. In addition to reporting individual cell temperatures, the RLEC also reports the current maximum and minimum cell temperature as a convenience.

The RLEC includes 12 balance resistors of 37.5 ohms each (actually two 75 ohm resistors in parallel) that can be switched across the positive and negative terminals of individual cell pairs to discharge the cell as needed for cell balancing. The MLEC sends upper and lower cell voltage balancing limits to the RLEC. If the cell voltage for a given cell is above the upper cell voltage balancing limit, the RLEC switches in (enables) the cell balance resistor for that cell. If the cell voltage for a given cell is below the lower cell voltage balancing limit, the RLEC switches out (disables) the cell balance resistor for that cell. When the RLEC is operating without an MLEC (i.e. the RLEC is not receiving any CAN messages from the MLEC), the RLEC uses default upper and lower cell voltage balancing limits of 4.15 V and 4.1 V respectively. Note that the RLEC automatically disables cell balance resistors during cell voltage measurements including the cell balance resistors on either side of the cell voltage currently being measured.

During operation, the RLEC performs low-level diagnostics and reports operational status to the MLEC via the CAN interface. Specifically, the RLEC checks for A/D faults on all analog signals including cell voltages 1 -- 12 read via the main cell voltage measurement circuit, cell temperatures, RLEC board temperature and the redundant cell 1 voltage measurement circuit. In addition, the RLEC verifies cell voltage measurements by comparing the primary cell 1 voltage measurement to the redundant cell 1 voltage measurement circuits and will set a fault if the readings differ by more than 50 mV. (Note that cell 1 is the first/lowest cell in the battery module.) The RLEC also periodically checks for high impedance cell voltage connections which would cause incorrect cell voltage measurements.

When 12V bias power is removed from the RLEC, the RLEC software stops execution without any specific shutdown sequence.

### 2.3 CAN Communications Overview

The MLEC communicates with the RLECs via a CAN bus interface internal to the battery pack. (Note that the MLEC communicates with the external system controller via a separate external CAN bus interface.) The MLEC acts as a master on the CAN bus sending broadcast commands and individual data requests to the RLECs. The RLEC sends cell voltages, temperatures and additional status to the MLEC in response to data requests from the MLEC.

The MLEC is programmed to request a full set of cell data from all RLECs in a round-robin fashion every 100 msec. At the start of each data collection cycle, the MLEC sends 6 broadcast CAN messages to all RLECs which contain cell voltage balancing commands. The MLEC then sends a set of 4 RLEC-specific data request CAN messages to individual RLECs every 6.25 msec (i.e. 6.25 msec/RLEC x 16 RLECs = 100 msec). Data requests are performed in sequence starting with RLEC 0, then RLEC 1, RLEC 2, etc. to RLEC 15 after which the MLEC cycles back to requesting data from RLEC 0. When the RLEC receives all 6 broadcast messages and all 4 data request messages addressed to its CAN address, it responds by sending a set of 13 data response CAN messages to the MLEC. The data response messages include various filtered and unfiltered versions of cell voltages, cell temperatures, module voltage, RLEC temperature and RLEC fault status. At the end of the data collection cycle, the MLEC uses the lowest cell voltage reported by the RLECs as a basis for the cell voltage balancing limits for the next data collection cycle.

### 2.4 Technical Specifications

| Specification | Value | Notes |
| --- | --- | --- |
| Module Configuration | 12S2P | |
| Cell Voltages/Module | 12 | 1 voltage measurement/cell pair |
| Cell Temps/Module | 12 | 1 temperature sensor/cell pair |
| Cell Type | Li-Ion | |
| Cell Chemistry | NMC | |
| Cell Capacity | 17.5 Ah | C/3 discharge rating |
| Cell Voltage Range | 30.0 V -- 49.2 V | 0 -- 100% SOC |
| Cell Nominal Voltage | 3.6 V | 50% SOC |
| Module Voltage Range | 2.5 V -- 4.1 V | 0 -- 100% SOC |
| Module Nominal Voltage | 43.2 V | 50% SOC |
| Module Capacity | 35 Ah | 2 cells in parallel |
| Module Energy | 1.5 kWh | Min. guaranteed C/3 discharge rating at Beginning of Life (BOL) |
| Balance Resistor | 37.5 ohms | 2 x 75 ohms in parallel |
| Nominal Bias Voltage | 12V | Supplied by MLEC |
| Battery Thermal Management | Passive convection cooling | |

---

## 3 CAN Interface

### 3.1 Electrical Interface and Communications Protocol

The MLEC communicates with the RLECs via an internal CAN bus. The internal CAN bus electrical specifications and communication bus protocol specifications are given below:

- **Signal Type:** Serial Communications Bus
- **Reference Standard:** ISO 11898 2.0B
- **Data Transfer Rate:** 500K Baud
- **Message ID Length:** 11 Bits
- **Max. Data Bytes:** 8
- **Multi-Byte Data Format:** Motorola format, i.e. Most Significant Byte (MSByte) first
- **Bit Format:** Most Significant Bit (MSBit) first
- **Tx Mode:** Broadcast messages and RLEC-specific messages
- **Terminating Node:** No

### 3.2 CAN Message Format

The internal CAN message format is shown below. Bit and byte numbering are also defined for reference purposes. Data bytes are numbered beginning with byte 0. Within a data byte, the least significant bit (LSB) is bit 0 which is the rightmost bit and the most significant bit (MSB) is bit 7 which is the leftmost bit. For multi-byte data such as 16-bit integers, the leftmost byte is the most significant byte (Motorola format). Note that there are a maximum of 8 data bytes per message.

```
| Msg. ID    | Dir-   | Data   | Data   | Data   | Data   | Data   | Data   | Data   | Data   | Data   |
| (11 bits)  | ection | Length | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
|            | (1 bit)| (4 bits)|       |        |        |        |        |        |        |        |
```

### 3.3 CAN Message Definitions

A summary of the RLEC CAN messages is shown in the table below. CAN messages are grouped into "Rx" and "Tx" categories referenced from the RLEC perspective. Note that this table does not include CAN messages used solely for reprogramming and certain diagnostic functions as these are considered EnerDel proprietary.

**Table 2 -- External CAN Message Summary**

| Msg ID | Msg Name | Rx/Tx | Period (msec.) | Notes |
| --- | --- | --- | --- | --- |
| 0x7E1 | Broadcast Message 1 | Rx | 100 | Broadcast message to all RLECs with RLEC configuration data |
| 0x7E2 | Broadcast Message 2 | Rx | 100 | Broadcast message to all RLECs with balancing limits & charge state info |
| 0x7E3 | Broadcast Message 3 | Rx | 100 | Broadcast message to all RLECs with cell balancing control values |
| 0x7E4 | Broadcast Message 4 | Rx | 100 | Broadcast message to all RLECs with cell balancing control values |
| 0x7E5 | Broadcast Message 5 | Rx | 100 | Broadcast message to all RLECs with cell balancing control values |
| 0x7E6 | Broadcast Message 6 | Rx | 100 | Broadcast message to all RLECs with max. and min. cell temp data |
| 0x406, 0x40A -- 0x40C | RLEC 0 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 0 data request |
| 0x426, 0x42A -- 0x42C | RLEC 1 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 1 data request |
| 0x446, 0x44A -- 0x44C | RLEC 2 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 2 data request |
| 0x466, 0x46A -- 0x46C | RLEC 3 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 3 data request |
| 0x486, 0x48A -- 0x48C | RLEC 4 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 4 data request |
| 0x4A6, 0x4AA -- 0x4AC | RLEC 5 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 5 data request |
| 0x4C6, 0x4CA -- 0x4CC | RLEC 6 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 6 data request |
| 0x4E6, 0x4EA -- 0x4EC | RLEC 7 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 7 data request |
| 0x506, 0x50A -- 0x50C | RLEC 8 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 8 data request |
| 0x526, 0x52A -- 0x52C | RLEC 9 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 9 data request |
| 0x546, 0x54A -- 0x54C | RLEC 10 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 10 data request |
| 0x566, 0x56A -- 0x56C | RLEC 11 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 11 data request |
| 0x586, 0x58A -- 0x58C | RLEC 12 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 12 data request |
| 0x5A6, 0x5AA -- 0x5AC | RLEC 13 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 13 data request |
| 0x5C6, 0x5CA -- 0x5CC | RLEC 14 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 14 data request |
| 0x5E6, 0x5EA -- 0x5EC | RLEC 15 Data Request Messages 6, 10 -- 12 | Rx | 100 | 4-part RLEC 15 data request |
| 0x001 -- 0x00D | RLEC 0 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 0 data response |
| 0x021 -- 0x02D | RLEC 1 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 1 data response |
| 0x041 -- 0x04D | RLEC 2 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 2 data response |
| 0x061 -- 0x06D | RLEC 3 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 3 data response |
| 0x081 -- 0x08D | RLEC 4 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 4 data response |
| 0x0A1 -- 0x0AD | RLEC 5 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 5 data response |
| 0x0C1 -- 0x0CD | RLEC 6 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 6 data response |
| 0x0E1 -- 0x0ED | RLEC 7 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 7 data response |
| 0x101 -- 0x10D | RLEC 8 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 8 data response |
| 0x121 -- 0x12D | RLEC 9 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 9 data response |
| 0x141 -- 0x14D | RLEC 10 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 10 data response |
| 0x161 -- 0x16D | RLEC 11 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 11 data response |
| 0x181 -- 0x18D | RLEC 12 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 12 data response |
| 0x1A1 -- 0x1AD | RLEC 13 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 13 data response |
| 0x1C1 -- 0x1CD | RLEC 14 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 14 data response |
| 0x1E1 -- 0x1ED | RLEC 15 Data Response Messages 1 -- 13 | Tx | N/A | 13-part RLEC 15 data response |

---

#### 3.3.1 Rx Messages (MLEC -> RLEC)

##### 3.3.1.1 CAN ID 0x7E1: Broadcast Message 1

The Broadcast Message 1 data format is shown below. The MLEC transmits Broadcast Message 1 at the start of each 100 msec. data collection cycle but the RLEC software only requires that Broadcast Message 1 be received once during initial establishment of communications between the MLEC and the RLEC. Thus in theory, the MLEC could transmit Broadcast Message 1 once at power-up and thereafter only when the data in Broadcast Message 1 changes (which should normally never happen).

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Bit 7 | Bit 6 | Bit 5 | Bit 4 | Bit 3 | Bit 2 | Bit 1 | Bit 0 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | System State [7:1] | | | | | | | Reserved (0) |
| 1 | Number of Cells [7:0] | | | | | | | |
| 2 | Number of Cell Temps [7:0] | | | | | | | |
| 3 | Reserved (0) | | | | Slave Balancing Enable [3:0] | | | |
| 4 | Reserved (0) | | | | Hybrid Balancing Enable [3:0] | | | |
| 5 | Reserved (0) | | | | | All Balance Resistors Off | All Balance Resistors On | RLEC Comm Fault |
| 6 | Min Filtered Cell Voltage (High Byte) [7:0] | | | | | | | |
| 7 | Min Filtered Cell Voltage (Low Byte) [7:0] | | | | | | | |

**Example:**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x7E1 | 0x01 | 0x0C | 0x0C | 0x01 | 0x01 | 0x00 | 0x05 | 0xBD |

*Interpretation:*

- System State = 1 (Normal Operation)
- Number of Cells = 12
- Number of Cell Temperatures = 12
- Slave Balancing Enable = True
- Hybrid Balancing Enable = True
- All Balance Resistors Off = False
- All Balance Resistors On = False
- RLEC Communications Fault = False
- Min. Filtered Cell Voltage = 3.584 V

**Signal Definitions:**

**3.3.1.1.1 System State**

- **Description:** MLEC operating state
- **Position:** Byte 0
- **Format:** Encoded
- **States:** 0 = Off(?), 1 = Normal Operation, 2 -- 255 = Reserved
- **Default Value:** 1
- **RLEC Processing:** Unknown
- **Prog. Guidelines:** For predictable RLEC operation, always set System State = 1.

**3.3.1.1.2 Number of Cells**

- **Description:** Number of cell pairs per battery module
- **Position:** Byte 1
- **Format:** Constant integer
- **Value:** 12
- **RLEC Processing:** Battery module cell configuration information for RLEC software.
- **Prog. Guidelines:** Always set to 12 for the A306 battery module hardware configuration.

**3.3.1.1.3 Number of Cell Temperatures**

- **Description:** Number of cell temperature sensors per battery module
- **Position:** Byte 2
- **Format:** Constant integer
- **Value:** 12
- **RLEC Processing:** Battery module cell temperature sensor configuration information for RLEC software.
- **Prog. Guidelines:** Always set to 12 for the A306 battery module hardware configuration.

**3.3.1.1.4 Slave Balancing Enable**

- **Description:** Master enable for normal cell balancing control in RLEC
- **Position:** Byte 3, Bits 0 -- 3
- **Format:** Boolean
- **States:** 0 = Cell balancing controlled by RLEC(?), 1 = Cell balancing controlled by MLEC (normal operation)
- **Default Value:** 1
- **RLEC Processing:** If Slave Balancing Enable = 1, the RLEC will perform cell balancing based on cell balance limits sent by the MLEC in CAN message ID 0x7E3. It is believed that if Slave Balancing Enable = 0, the RLEC will set balance resistor outputs based on the Mode 4 Balance Resistor Override Masks/Outputs in RLEC Data Request Message 6 however this has not been verified.
- **Prog. Guidelines:** For predictable RLEC operation, always set Slave Balancing Enable = 1.

**3.3.1.1.5 Hybrid Balancing Enable**

- **Description:** Master enable for hybrid cell balancing control in RLEC
- **Position:** Byte 4, Bits 0 -- 3
- **Format:** Boolean
- **States:** 0 = Hybrid cell balancing disabled, 1 = Hybrid cell balancing enabled
- **Default Value:** 1
- **RLEC Processing:** The effect of the Hybrid Balancing Enable signal on RLEC cell balancing operation is unknown.
- **Prog. Guidelines:** It is believed that setting Hybrid Balancing Enable = 1 has no negative effect on RLEC cell balancing operation and thus this is the recommended default value.

**3.3.1.1.6 All Balance Resistors Off**

- **Description:** A battery pack status flag set by the MLEC indicating that all balance resistors in all battery modules are currently reported as disabled (i.e. switched off) by the associated RLECs.
- **Position:** Byte 5, Bit 2
- **Format:** Boolean
- **States:** 0 = All balance resistors not disabled, 1 = All balance resistors disabled
- **Default Value:** 0
- **RLEC Processing:** None
- **Prog. Guidelines:** This bit is for informational purposes only and has no effect on the RLEC.

**3.3.1.1.7 All Balance Resistors On**

- **Description:** A battery pack status flag set by the MLEC indicating that all balance resistors in all battery modules are currently reported as enabled (i.e. switched on) by the associated RLECs.
- **Position:** Byte 5, Bit 1
- **Format:** Boolean
- **States:** 0 = All balance resistors not enabled, 1 = All balance resistors enabled
- **Default Value:** 0
- **RLEC Processing:** None
- **Prog. Guidelines:** This bit is for informational purposes only and has no effect on the RLEC.

**3.3.1.1.8 RLEC Communications Fault**

- **Description:** A flag that indicates the MLEC has lost communications with one or more RLECs
- **Position:** Byte 5, Bit 0
- **Format:** Boolean
- **States:** 0 = MLEC communications with all RLECs OK, 1 = MLEC has lost communication with one or more RLECs
- **Default Value:** 0
- **RLEC Processing:** None
- **Prog. Guidelines:** This bit is for informational purposes only and has no effect on the RLEC.

**3.3.1.1.9 Minimum Filtered Cell Voltage**

- **Description:** Lowest filtered cell voltage currently reported by all RLECs in the battery pack
- **Position:** Bytes 6 -- 7
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** None
- **Prog. Guidelines:** This parameter is for informational purposes only and has no effect on the RLEC.

---

##### 3.3.1.2 CAN ID 0x7E2: Broadcast Message 2

The Broadcast Message 2 data format is shown below. The MLEC transmits Broadcast Message 2 at the start of each 100 msec. data collection cycle however none of the data is used by the RLEC during normal operation. It is currently unknown whether the RLEC actually requires that this message be received during normal operation but this may easily be determined via system testing.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Hybrid Balancing Upper Limit (High Byte) |
| 1 | Hybrid Balancing Upper Limit (Low Byte) |
| 2 | Hybrid Balancing Lower Limit (High Byte) |
| 3 | Hybrid Balancing Lower Limit (Low Byte) |
| 4 | Charging Flag |
| 5 | Charge State |
| 6 | Charge Enable |
| 7 | Charge Enable Off Cold |

**Example:**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x7E2 | 0x00 | 0x0A | 0x00 | 0x0A | 0x00 | 0x00 | 0x01 | 0x00 |

*Interpretation:*

- Hybrid Balancing Upper Limit = TBD (10 x unknown resolution)
- Hybrid Balancing Lower Limit = TBD (10 x unknown resolution)
- Charging Flag = False
- Charge State = 0 (TBD)
- Charge Enable = True
- Charge Enable Off Cold = False

**Signal Definitions:**

**3.3.1.2.1 Hybrid Balancing Upper Limit**

- **Description:** Upper cell voltage limit for hybrid cell balancing
- **Position:** Bytes 0 -- 1
- **Format:** Unsigned integer
- **Range:** TBD
- **Resolution:** TBD
- **Default Value:** 10
- **RLEC Processing:** TBD
- **Prog. Guidelines:** It is believed that setting Hybrid Balancing Upper Limit = 10 has no negative effect on RLEC cell balancing operation and thus this is the recommended default value.

**3.3.1.2.2 Hybrid Balancing Lower Limit**

- **Description:** Lower cell voltage limit for hybrid cell balancing
- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** TBD
- **Resolution:** TBD
- **Default Value:** 10
- **RLEC Processing:** TBD
- **Prog. Guidelines:** It is believed that setting Hybrid Balancing Lower Limit = 10 has no negative effect on RLEC cell balancing operation and thus this is the recommended default value.

**3.3.1.2.3 Charging Flag**

- **Description:** Charging in progress flag(?)
- **Position:** Byte 4
- **Format:** Boolean
- **States:** 0 = Charging not in progress(?), 1 = Charging in progress(?)
- **Default Value:** 0
- **RLEC Processing:** Unknown
- **Prog. Guidelines:** It is currently assumed that Charging Flag has no effect on RLEC operation however for predictable RLEC operation, always set Charging Flag = 0.

**3.3.1.2.4 Charge State**

- **Description:** External charger state(?)
- **Position:** Byte 5
- **Format:** Encoded(?)
- **States:** TBD
- **Default Value:** 0
- **RLEC Processing:** Unknown
- **Prog. Guidelines:** It is currently assumed that Charge State has no effect on RLEC operation however for predictable RLEC operation, always set Charge State = 0.

**3.3.1.2.5 Charge Enable**

- **Description:** Master charge enable flag(?)
- **Position:** Byte 6
- **Format:** Boolean
- **States:** 0 = Charging disabled(?), 1 = Charging enabled(?)
- **Default Value:** 1
- **RLEC Processing:** Unknown
- **Prog. Guidelines:** It is believed that setting Charge Enable = 1 has no negative effect on RLEC operation and thus this is the recommended default value.

**3.3.1.2.6 Charge Enable Off Cold**

- **Description:** Master charge disable at cold temperatures flag(?)
- **Position:** Byte 7
- **Format:** Boolean
- **States:** 0 = Charging not disabled at cold temperatures(?), 1 = Charging disabled at cold temperatures(?)
- **Default Value:** 0
- **RLEC Processing:** Unknown
- **Prog. Guidelines:** It is currently assumed that Charge Enable Off Cold has no effect on RLEC operation however for predictable RLEC operation, always set Charge Enable Off Cold = 0.

---

##### 3.3.1.3 CAN ID 0x7E3: Broadcast Message 3

The Broadcast Message 3 data format is shown below. The MLEC transmits Broadcast Message 3 at the start of each 100 msec. data collection cycle.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Cell Balancing Upper Limit (High Byte) |
| 1 | Cell Balancing Upper Limit (Low Byte) |
| 2 | Cell Balancing Lower Limit (High Byte) |
| 3 | Cell Balancing Lower Limit (Low Byte) |
| 4 | Cell Balancing Differential Voltage Limit (High Byte) |
| 5 | Cell Balancing Differential Voltage Limit (Low Byte) |
| 6 | Cell Balancing Differential Voltage (High Byte) |
| 7 | Cell Balancing Differential Voltage (Low Byte) |

**Example:**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x7E3 | 0x04 | 0x00 | 0x04 | 0x00 | 0x00 | 0x09 | 0x00 | 0x03 |

*Interpretation:*

- Cell Balancing Upper Limit = 2.5 V
- Cell Balancing Lower Limit = 2.5 V
- Cell Balancing Differential Voltage Limit = 0.022 V
- Cell Balancing Differential Voltage = 0.0073 V

**Signal Definitions:**

**3.3.1.3.1 Cell Balancing Upper Limit**

- **Description:** Upper cell voltage limit for normal cell balancing
- **Position:** Bytes 0 -- 1
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** The RLEC will enable the cell balancing resistor for any cell voltage which is above the Cell Balancing Upper Limit.
- **Prog. Guidelines:** It is recommended to set Cell Balancing Upper Limit = lowest cell voltage in the battery pack + 25 mV.

**3.3.1.3.2 Cell Balancing Lower Limit**

- **Description:** Lower cell voltage limit for normal cell balancing
- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** The RLEC will disable the cell balancing resistor for any cell voltage which is below the Cell Balancing Lower Limit.
- **Prog. Guidelines:** It is recommended to set Cell Balancing Lower Limit = lowest cell voltage in the battery pack + 25 mV (i.e. = Cell Balancing Upper Limit).

**3.3.1.3.3 Cell Balancing Voltage Differential Limit**

- **Description:** Min. voltage differential between cell balancing upper and lower limits(?)
- **Position:** Bytes 4 -- 5
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** It is believed that Cell Balancing Voltage Differential Limit is a legacy parameter which no longer has any effect on RLEC operation.
- **Prog. Guidelines:** As a precaution, it is recommended to set Cell Balancing Voltage Differential Limit to a constant value of 0.022 V.

**3.3.1.3.4 Cell Balancing Differential Voltage**

- **Description:** Min. cell voltage hysteresis required to change state of balancing resistors (i.e. to switch from enabled to disabled)(?)
- **Position:** Bytes 6 -- 7
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** It is unknown whether Cell Balancing Differential Voltage Differential has any effect on RLEC operation.
- **Prog. Guidelines:** It is believed that setting Cell Balancing Differential Voltage to a constant value of 0.0073 V has no negative effect on RLEC operation and thus this is the recommended default value.

---

##### 3.3.1.4 CAN ID 0x7E4: Broadcast Message 4

The Broadcast Message 4 data format is shown below. The MLEC transmits Broadcast Message 4 at the start of each 100 msec. data collection cycle however none of the data is used by the RLEC during normal operation. It is currently unknown whether the RLEC actually requires that this message be received during normal operation but this may easily be determined via system testing.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Pre-Balance Delta (High Byte) |
| 1 | Pre-Balance Delta (Low Byte) |
| 2 | Temp Adjusted RLEC Temp Limit |
| 3 | Temp Adjusted Cell Voltage Limit |
| 4 | Max. Resistance Temp Adjustment |
| 5 | Temp Adjusted Hysteresis |
| 6 | Temp Adjusted Resistance Time (High Byte) |
| 7 | Temp Adjusted Resistance Time (Low Byte) |

**Example:**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x7E4 | 0x00 | 0x09 | 0x46 | 0x2D | 0x0A | 0x02 | 0x00 | 0x4B |

*Interpretation:*

- Pre-Balance Delta = 0.022 V(?)
- Temp Adjusted RLEC Temp Limit(?) = TBD
- Temp Adjusted Cell Voltage Limit(?) = TBD
- Max. Resistance Temp Adjustment(?) = TBD
- Temp Adjusted Hysteresis(?) = TBD
- Temp Adjusted Resistance Time(?) = TBD

**Signal Definitions:**

**3.3.1.4.1 Pre-Balance Delta**

- **Description:** Unknown
- **Position:** Bytes 0 -- 1
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V(?)
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x0009 (0.022 V)

**3.3.1.4.2 Temp Adjusted RLEC Temperature Limit**

- **Description:** Unknown
- **Position:** Byte 2
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x46

**3.3.1.4.3 Temp Adjusted Cell Voltage Limit**

- **Description:** Unknown
- **Position:** Byte 3
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x2D

**3.3.1.4.4 Max. Resistance Temp Adjustment**

- **Description:** Unknown
- **Position:** Byte 4
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x0A

**3.3.1.4.5 Temp Adjusted Hysteresis**

- **Description:** Unknown
- **Position:** Byte 5
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x02

**3.3.1.4.6 Temp Adjusted Resistance Time**

- **Description:** Unknown
- **Position:** Bytes 6 -- 7
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 0x004B

---

##### 3.3.1.5 CAN ID 0x7E5: Broadcast Message 5

The Broadcast Message 5 data format is shown below. The MLEC transmits Broadcast Message 5 at the start of each 100 msec. data collection cycle however none of the data is used by the RLEC during normal operation.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Cell Warmup Temp |
| 1 | Cell Warmup Hysteresis |
| 2 | Min. Cell Voltage Balancing Limit (High Byte) |
| 3 | Min. Cell Voltage Balancing Limit (Low Byte) |
| 4 | Low Cell Voltage Balancing Limit (High Byte) |
| 5 | Low Cell Voltage Balancing Limit (Low Byte) |
| 6 | Max. Filtered Cell Voltage (High Byte) |
| 7 | Max. Filtered Cell Voltage (Low Byte) |

**Example:**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x7E5 | 0x05 | 0x02 | 0x03 | 0x51 | 0x03 | 0xAE | 0x05 | 0xCA |

*Interpretation:*

- Cell Warmup Temperature = 5 degrees C(?)
- Cell Warmup Hysteresis = 2 degrees C(?)
- Min. Cell Voltage Balancing Limit = 2.0 V
- Low Cell Voltage Balancing Limit = 2.3 V
- Max. Filtered Cell Voltage = 3.62 V

**Signal Definitions:**

**3.3.1.5.1 Cell Warmup Temperature**

- **Description:** Min. cell temperature for cell balancing(?)
- **Position:** Byte 0
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 5 degrees C

**3.3.1.5.2 Cell Warmup Hysteresis**

- **Description:** Required cell temperature hysteresis for enabling cell balancing at low temperatures(?)
- **Position:** Byte 1
- **Format:** Signed short integer(?)
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **RLEC Processing:** Believed to be for non-A306 applications.
- **Default:** 2 degrees C

**3.3.1.5.3 Min. Cell Voltage Balancing Limit**

- **Description:** The absolute cell voltage limit below which cell balancing will not be enabled.
- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** The RLEC will not enable the balance resistor of any cell with a cell voltage below this limit.
- **Prog. Guidelines:** Recommended: 2.0 V.

**3.3.1.5.4 Low Cell Voltage Balancing Limit**

- **Description:** The cell voltage limit below which the RLEC will limit the cell balancing resistor duty cycle(?)
- **Position:** Bytes 4 -- 5
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **Prog. Guidelines:** Recommended: 2.3 V.

**3.3.1.5.5 Max. Filtered Cell Voltage**

- **Description:** Highest filtered cell voltage currently reported by all RLECs in the battery pack.
- **Position:** Bytes 6 -- 7
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **RLEC Processing:** Informational only, no effect on RLEC.

---

##### 3.3.1.6 CAN ID 0x7E6: Broadcast Message 6

The Broadcast Message 6 data format is shown below. The MLEC transmits Broadcast Message 6 at the start of each 100 msec. data collection cycle however the message is intended for a specific pack cycler only and none of the data is used by the RLEC during normal operation. The RLEC does NOT require that this message be received during normal operation.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | All RLECs | Periodic | 100 msec. | 2 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Max. Filtered Cell Temp |
| 1 | Min. Filtered Cell Temp |

**Example:**

| Msg ID | Byte 0 | Byte 1 |
| --- | --- | --- |
| 0x7E6 | 0x23 | 0x1E |

*Interpretation:*

- Max. Filtered Cell Temperature = 35 degrees C
- Min. Filtered Cell Temperature = 30 degrees C

**Signal Definitions:**

**3.3.1.6.1 Max. Filtered Cell Temperature**

- **Description:** Highest filtered cell temperature reported by all RLECs in the battery pack.
- **Position:** Byte 0
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **RLEC Processing:** Informational, no effect on RLEC.

**3.3.1.6.2 Min. Filtered Cell Temperature**

- **Description:** Lowest filtered cell temperature reported by all RLECs in the battery pack.
- **Position:** Byte 1
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **RLEC Processing:** Informational, no effect on RLEC.

---

##### 3.3.1.7 RLEC 0 -- 15 Data Request Message 6

The RLEC n (where n = 0 -- 15) Data Request Message 6 data format is shown below. The MLEC transmits Data Request Message 6 as part of a set of 4 Data Request Messages sent to each RLEC every 100 msec. data collection cycle. When an RLEC receives a complete set of 4 Data Request Messages, it responds by sending a set of 13 Data Response Messages to the MLEC.

**CAN ID Formula:** RLEC n Data Request Message 6 CAN ID = 0x400 + (n x 0x20) + 0x06

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | RLEC n | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Bit 7 | Bit 6 | Bit 5 | Bit 4 | Bit 3 | Bit 2 | Bit 1 | Bit 0 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | Reserved | | | Mode 4 A/D Input Override Enable | Reserved | | | Mode 4 Balance Resistor Override Enable |
| 1 | Mode 4 Balance Resistor 9 -- 12 Output Override Mask [7:0] (bits for resistors 12-9) | | | | | | | |
| 2 | Mode 4 Balance Resistor 1 -- 8 Output Override Mask [7:0] (bits for resistors 8-1) | | | | | | | |
| 3 | Reserved | | | | | Mode 4 Balance Resistor 9 -- 12 Override Outputs [3:0] | | |
| 4 | Mode 4 Balance Resistor 1 -- 8 Override Outputs [7:0] | | | | | | | |
| 5 | Mode 4 Cell Voltage Override Control [7:0] | | | | | | | |
| 6 | Reserved | | | | | Mode 4 Cell Voltage 9 -- 12 Override Mask [3:0] | | |
| 7 | Mode 4 Cell Voltage 1 -- 8 Override Mask [7:0] | | | | | | | |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x406 | 0x00 | 0x00 | 0x00 | 0x00 | 0x00 | 0x00 | 0x00 | 0x00 |

All Mode 4 overrides = False/disabled (normal operation).

**Signal Definitions:**

**3.3.1.7.1 Mode 4 Balance Resistor Override Enable**

- **Description:** Diagnostic control parameter to override RLEC balance resistor outputs.
- **Position:** Byte 0, bits 0 -- 3
- **Format:** Boolean
- **States:** 0 = Normal operation, 1 = Enable "Mode 4" diagnostic override
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

**3.3.1.7.2 Mode 4 A/D Input Override Enable**

- **Description:** Diagnostic control parameter to override RLEC A/D inputs.
- **Position:** Byte 0, bits 4 -- 7
- **Format:** Boolean
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

**3.3.1.7.3 Mode 4 Balance Resistor 1 -- 12 Output Override Mask**

- **Position:** Byte 1, bits 0 -- 7 and Byte 2, bits 0 -- 3
- **Format:** Bit mask
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

**3.3.1.7.4 Mode 4 Balance Resistor 1 -- 12 Override Outputs**

- **Position:** Byte 3, bits 0 -- 7 and Byte 4, bits 0 -- 3
- **Format:** Boolean
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

**3.3.1.7.5 Mode 4 Cell Voltage Override Enable**

- **Description:** Diagnostic control parameter to override RLEC cell voltage inputs.
- **Position:** Byte 5
- **Format:** Boolean
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

**3.3.1.7.6 Mode 4 Cell Voltage 1 -- 12 Override Mask**

- **Position:** Byte 6, bits 0 -- 7 and Byte 7, bits 0 -- 3
- **Format:** Bit mask
- **Default:** 0
- **Prog. Guidelines:** Always set to 0.

---

##### 3.3.1.8 RLEC 0 -- 15 Data Request Message 10

**CAN ID Formula:** RLEC n Data Request Message 10 CAN ID = 0x400 + (n x 0x20) + 0x0A

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | RLEC n | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Mode 4 A/D Input Override Mask (High Byte) |
| 1 | Mode 4 A/D Input Override Mask (Low Byte) |
| 2 | Mode 4 Cell 1 Diagnostic Voltage Override (High Byte) |
| 3 | Mode 4 Cell 1 Diagnostic Voltage Override (Low Byte) |
| 4 | Mode 4 Zero Capacitor Voltage Override (High Byte) |
| 5 | Mode 4 Zero Capacitor Voltage Override (Low Byte) |
| 6 | Mode 4 Module Voltage Override (High Byte) |
| 7 | Mode 4 Module Voltage Override (Low Byte) |

All diagnostic overrides. Default: all 0x00. Always set to 0 for normal operation.

**Signal Definitions:**

**3.3.1.8.1 Mode 4 A/D Input Override Mask**

- **Position:** Bytes 0 -- 1
- **Format:** Bit mask
- **Default:** 0

**3.3.1.8.2 Mode 4 Cell 1 Diagnostic Voltage Override**

- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **Default:** 0

**3.3.1.8.3 Mode 4 Zero Capacitor Voltage Override**

- **Position:** Bytes 4 -- 5
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **Default:** 0

**3.3.1.8.4 Mode 4 Module Voltage Override**

- **Position:** Bytes 6 -- 7
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **Default:** 0

---

##### 3.3.1.9 RLEC 0 -- 15 Data Request Message 11

**CAN ID Formula:** RLEC n Data Request Message 11 CAN ID = 0x400 + (n x 0x20) + 0x0B

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | RLEC n | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Mode 4 Cell Temp 1 Override |
| 1 | Mode 4 Cell Temp 2 Override |
| 2 | Mode 4 Cell Temp 3 Override |
| 3 | Mode 4 Cell Temp 4 Override |
| 4 | Mode 4 Cell Temp 5 Override |
| 5 | Mode 4 Cell Temp 6 Override |
| 6 | Mode 4 Cell Temp 7 Override |
| 7 | Mode 4 Cell Temp 8 Override |

All signed short integer, range -128 degrees C to 127 degrees C, resolution 1 degree C. Default: 0. Always set to 0 for normal operation.

---

##### 3.3.1.10 RLEC 0 -- 15 Data Request Message 12

**CAN ID Formula:** RLEC n Data Request Message 12 CAN ID = 0x400 + (n x 0x20) + 0x0C

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| MLEC | RLEC n | Periodic | 100 msec. | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Mode 4 Cell Temp 9 Override |
| 1 | Mode 4 Cell Temp 10 Override |
| 2 | Mode 4 Cell Temp 11 Override |
| 3 | Mode 4 Cell Temp 12 Override |
| 4 | Mode 4 RLEC Temp Override |
| 5 | Mode 4 Heater Temp Override |
| 6 | Number of Cells |
| 7 | Number of Cell Temperatures |

Temps 9 -- 12, RLEC temp, Heater temp: signed short integer, range -128 degrees C to 127 degrees C, resolution 1 degree C. Default: 0.

Number of Cells: constant integer, value 12. RLEC-specific config; believed to override Broadcast Message 1 value if non-zero.

Number of Cell Temperatures: constant integer, value 12. RLEC-specific config.

> **Note on Heater Temp:** The RLEC heater temperature input is related to a previous RLEC hardware design. The current RLEC hardware design does not include an actual heater temperature input.

---

#### 3.3.2 Tx Messages (RLEC -> MLEC)

##### 3.3.2.1 RLEC 0 -- 15 Data Response Message 1

**CAN ID Formula:** RLEC n Data Response Message 1 CAN ID = 0x001 + (n x 0x20) + 0x00

The RLEC transmits a set of 13 Data Response Messages to the MLEC after receiving a complete set of 4 Data Request Messages sent by the MLEC every 100 msec. data collection cycle.

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| RLEC n | MLEC | Trigger Event | N/A | 8 |

**Byte Layout:** Filtered Cell Voltages 1 -- 4

| Byte | Content |
| --- | --- |
| 0 | Filtered Cell Voltage 1 (High Byte) |
| 1 | Filtered Cell Voltage 1 (Low Byte) |
| 2 | Filtered Cell Voltage 2 (High Byte) |
| 3 | Filtered Cell Voltage 2 (Low Byte) |
| 4 | Filtered Cell Voltage 3 (High Byte) |
| 5 | Filtered Cell Voltage 3 (Low Byte) |
| 6 | Filtered Cell Voltage 4 (High Byte) |
| 7 | Filtered Cell Voltage 4 (Low Byte) |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x001 | 0x05 | 0xC3 | 0x05 | 0xC8 | 0x05 | 0xBD | 0x05 | 0xCA |

*Interpretation:*

- Filtered Cell Voltage 1 = 3.599 V
- Filtered Cell Voltage 2 = 3.611 V
- Filtered Cell Voltage 3 = 3.584 V
- Filtered Cell Voltage 4 = 3.616 V

All filtered cell voltages: Unsigned integer, Range: 0 -- 5 V, Resolution: 0.00244 V. MLEC uses filtered cell voltages for all cell voltage processing, e.g. SOC calculations, current limiting, fault detection, etc.

---

##### 3.3.2.2 RLEC 0 -- 15 Data Response Message 2

**CAN ID Formula:** RLEC n Data Response Message 2 CAN ID = 0x001 + (n x 0x20) + 0x01

**Byte Layout:** Filtered Cell Voltages 5 -- 8 (same format as Response Message 1)

---

##### 3.3.2.3 RLEC 0 -- 15 Data Response Message 3

**CAN ID Formula:** RLEC n Data Response Message 3 CAN ID = 0x001 + (n x 0x20) + 0x02

**Byte Layout:** Filtered Cell Voltages 9 -- 12 (same format as Response Message 1)

---

##### 3.3.2.4 RLEC 0 -- 15 Data Response Message 4

**CAN ID Formula:** RLEC n Data Response Message 4 CAN ID = 0x001 + (n x 0x20) + 0x03

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| RLEC n | MLEC | Trigger Event | N/A | 8 |

**Byte Layout:**

| Byte | Bit 7 | Bit 6 | Bit 5 | Bit 4 | Bit 3 | Bit 2 | Bit 1 | Bit 0 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | Max. Filtered Cell Voltage (High Byte) | | | | | | | |
| 1 | Max. Filtered Cell Voltage (Low Byte) | | | | | | | |
| 2 | Min. Filtered Cell Voltage (High Byte) | | | | | | | |
| 3 | Min. Filtered Cell Voltage (Low Byte) | | | | | | | |
| 4 | Filtered RLEC Temp | | | | | | | |
| 5 | Reserved | | | | Cell 12 Bal Res | Cell 11 Bal Res | Cell 10 Bal Res | Cell 9 Bal Res |
| 6 | Cell 8 Bal Res | Cell 7 Bal Res | Cell 6 Bal Res | Cell 5 Bal Res | Cell 4 Bal Res | Cell 3 Bal Res | Cell 2 Bal Res | Cell 1 Bal Res |
| 7 | Cell 1 Voltage Fault | Zero Cap Voltage Fault | Module Voltage A/D Fault | Cell Voltage A/D Fault | Cell Voltage Connection Fault | RLEC Temp A/D Fault | Cell Temp A/D Fault | Cell 1 A/D Fault |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x004 | 0x05 | 0xCA | 0x05 | 0xBD | 0x23 | 0x05 | 0x55 | 0x00 |

*Interpretation:*

- Max. Filtered Cell Voltage = 3.616 V
- Min. Filtered Cell Voltage = 3.584 V
- Filtered RLEC Temp = 35 degrees C
- Cell Balance Resistors 1, 3, 5, 7, 9, 11 = ON
- Cell Balance Resistors 2, 4, 6, 8, 10, 12 = OFF
- All RLEC Faults = False

**Signal Definitions:**

**3.3.2.4.1 Max. Filtered Cell Voltage**

- **Description:** Highest filtered cell voltage for this RLEC.
- **Position:** Bytes 0 -- 1
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V

**3.3.2.4.2 Min. Filtered Cell Voltage**

- **Description:** Lowest filtered cell voltage for this RLEC.
- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V

**3.3.2.4.3 Filtered RLEC Temperature**

- **Description:** Filtered RLEC board temperature.
- **Position:** Byte 4
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **MLEC Processing:** MLEC uses this to check for RLEC overtemperature faults.

**3.3.2.4.4 Cell Balance Resistor Outputs 1 -- 12**

- **Description:** Current status of cell balance resistor outputs 1 -- 12.
- **Position:** Bytes 5 -- 6
- **Format:** Boolean per bit
- **States:** 0 = disabled (off), 1 = enabled (on)
- **MLEC Processing:** Informational.

**3.3.2.4.5 Cell 1 A/D Fault**

- **Description:** Cell 1 redundant voltage measurement circuit A/D fault flag.
- **Position:** Byte 7, Bit 0
- **Format:** Boolean
- **States:** 0 = No fault, 1 = Cell 1 A/D fault
- **Severity:** CRITICAL fault -- MLEC opens main contactors.

**3.3.2.4.6 Cell Temp A/D Fault**

- **Description:** Cell temperature measurement circuit A/D fault flag.
- **Position:** Byte 7, Bit 1
- **Format:** Boolean
- **Severity:** Not critical -- MLEC does not open contactors.

**3.3.2.4.7 RLEC Temp A/D Fault**

- **Description:** RLEC board temperature measurement circuit A/D fault flag.
- **Position:** Byte 7, Bit 2
- **Format:** Boolean
- **Severity:** Not critical.

**3.3.2.4.8 Cell Voltage Connection Fault**

- **Description:** High impedance cell voltage connection fault flag.
- **Position:** Byte 7, Bit 3
- **Format:** Boolean
- **Severity:** CRITICAL fault -- MLEC opens main contactors.

**3.3.2.4.9 Cell Voltage A/D Fault**

- **Description:** Cell primary voltage measurement circuit A/D fault flag.
- **Position:** Byte 7, Bit 4
- **Format:** Boolean
- **Severity:** CRITICAL fault -- MLEC opens main contactors.

**3.3.2.4.10 Module Voltage A/D Fault**

- **Description:** Module voltage measurement circuit A/D fault flag.
- **Position:** Byte 7, Bit 5
- **Format:** Boolean
- **Severity:** Not critical from RLEC perspective, but MLEC uses module voltage to validate cell voltages; when invalid, validation checks fail and MLEC ultimately opens main contactors.

**3.3.2.4.11 Zero Capacitor Voltage Fault**

- **Description:** Zero capacitor voltage fault flag.
- **Position:** Byte 7, Bit 6
- **Format:** Boolean
- **Notes:** Legacy from earlier RLEC hardware design, no longer valid. Should never be set.

**3.3.2.4.12 Cell 1 Voltage Fault**

- **Description:** Primary cell 1 voltage measurement differs from redundant cell 1 voltage measurement by at least 50 mV.
- **Position:** Byte 7, Bit 7
- **Format:** Boolean
- **Severity:** CRITICAL fault -- MLEC opens main contactors.

---

##### 3.3.2.5 RLEC 0 -- 15 Data Response Message 5

**CAN ID Formula:** RLEC n Data Response Message 5 CAN ID = 0x001 + (n x 0x20) + 0x04

**Byte Layout:** Unfiltered Cell Voltages 1 -- 4. Same format as filtered voltages. Unsigned integer, 0 -- 5 V, 0.00244 V resolution. Ignored by MLEC.

---

##### 3.3.2.6 RLEC 0 -- 15 Data Response Message 6

**CAN ID Formula:** RLEC n Data Response Message 6 CAN ID = 0x001 + (n x 0x20) + 0x05

**Byte Layout:** Unfiltered Cell Voltages 5 -- 8. Ignored by MLEC.

---

##### 3.3.2.7 RLEC 0 -- 15 Data Response Message 7

**CAN ID Formula:** RLEC n Data Response Message 7 CAN ID = 0x001 + (n x 0x20) + 0x06

**Byte Layout:** Unfiltered Cell Voltages 9 -- 12. Ignored by MLEC.

---

##### 3.3.2.8 RLEC 0 -- 15 Data Response Message 8

**CAN ID Formula:** RLEC n Data Response Message 8 CAN ID = 0x001 + (n x 0x20) + 0x07

**Byte Layout:** Cell Voltage 1 -- 4 Raw A/D Data. Unsigned integer, 0 -- 5 V, 0.00244 V resolution. Ignored by MLEC.

---

##### 3.3.2.9 RLEC 0 -- 15 Data Response Message 9

**CAN ID Formula:** RLEC n Data Response Message 9 CAN ID = 0x001 + (n x 0x20) + 0x08

**Byte Layout:** Cell Voltage 5 -- 8 Raw A/D Data. Ignored by MLEC.

---

##### 3.3.2.10 RLEC 0 -- 15 Data Response Message 10

**CAN ID Formula:** RLEC n Data Response Message 10 CAN ID = 0x001 + (n x 0x20) + 0x09

**Byte Layout:** Cell Voltage 9 -- 12 Raw A/D Data. Ignored by MLEC.

---

##### 3.3.2.11 RLEC 0 -- 15 Data Response Message 11

**CAN ID Formula:** RLEC n Data Response Message 11 CAN ID = 0x001 + (n x 0x20) + 0x0A

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| RLEC n | MLEC | Trigger Event | N/A | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Redundant Cell Voltage 1 (High Byte) |
| 1 | Redundant Cell Voltage 1 (Low Byte) |
| 2 | Zero Cap Voltage Raw A/D Data (High Byte) |
| 3 | Zero Cap Voltage Raw A/D Data (Low Byte) |
| 4 | Module Voltage Raw A/D Data (High Byte) |
| 5 | Module Voltage Raw A/D Data (Low Byte) |
| 6 | Filtered Module Voltage (High Byte) |
| 7 | Filtered Module Voltage (Low Byte) |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x00B | 0x05 | 0xC8 | 0x00 | 0x12 | 0x0D | 0xDE | 0x0D | 0xD7 |

*Interpretation:*

- Redundant Cell Voltage 1 = 3.611 V
- Zero Capacitor Voltage Raw A/D Data = 0.044 V
- Module Voltage Raw A/D Data = 43.31 V
- Filtered Module Voltage = 43.23 V

**Signal Definitions:**

**3.3.2.11.1 Redundant Cell Voltage 1**

- **Description:** Filtered redundant cell voltage 1 measurement from secondary cell voltage 1 measurement circuit.
- **Position:** Bytes 0 -- 1
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **MLEC Processing:** Ignored by MLEC.
- **Notes:** RLEC compares this to unfiltered cell voltage 1 and sets Cell 1 Voltage Fault if they differ by more than 50 mV.

**3.3.2.11.2 Zero Capacitor Voltage Raw A/D Data**

- **Position:** Bytes 2 -- 3
- **Format:** Unsigned integer
- **Range:** 0 -- 5 V
- **Resolution:** 0.00244 V
- **Notes:** Legacy, ignored by MLEC. Should be close to 0 V.

**3.3.2.11.3 Module Voltage Raw A/D Data**

- **Position:** Bytes 4 -- 5
- **Format:** Unsigned integer
- **Range:** 0 -- 60 V
- **Resolution:** 0.0122 V
- **Notes:** Raw data, ignored by MLEC.

**3.3.2.11.4 Filtered Module Voltage**

- **Position:** Bytes 6 -- 7
- **Format:** Unsigned integer
- **Range:** 0 -- 60 V
- **Resolution:** 0.0122 V
- **MLEC Processing:** MLEC uses this to detect cell voltage measurement faults by comparing to sum of filtered cell voltages, and to detect faults of other filtered module voltages by comparing each to the average.
- **Notes:** Invalid if module voltage A/D fault is present.

---

##### 3.3.2.12 RLEC 0 -- 15 Data Response Message 12

**CAN ID Formula:** RLEC n Data Response Message 12 CAN ID = 0x001 + (n x 0x20) + 0x0B

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| RLEC n | MLEC | Trigger Event | N/A | 8 |

**Byte Layout:** Filtered Cell Temperatures 1 -- 8

| Byte | Content |
| --- | --- |
| 0 | Filtered Cell Temp 1 |
| 1 | Filtered Cell Temp 2 |
| 2 | Filtered Cell Temp 3 |
| 3 | Filtered Cell Temp 4 |
| 4 | Filtered Cell Temp 5 |
| 5 | Filtered Cell Temp 6 |
| 6 | Filtered Cell Temp 7 |
| 7 | Filtered Cell Temp 8 |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x00C | 0x1D | 0x1E | 0x1E | 0x1D | 0x1D | 0x20 | 0x1F | 0x1E |

*Interpretation:*

- Filtered Cell Temp 1 = 29 degrees C
- Filtered Cell Temp 2 = 30 degrees C
- Filtered Cell Temp 3 = 30 degrees C
- Filtered Cell Temp 4 = 29 degrees C
- Filtered Cell Temp 5 = 29 degrees C
- Filtered Cell Temp 6 = 32 degrees C
- Filtered Cell Temp 7 = 31 degrees C
- Filtered Cell Temp 8 = 30 degrees C

All: Signed short integer, Range: -128 degrees C to 127 degrees C, Resolution: 1 degree C. MLEC monitors for over/undertemperature faults and limits max/min discharge current.

---

##### 3.3.2.13 RLEC 0 -- 15 Data Response Message 13

**CAN ID Formula:** RLEC n Data Response Message 13 CAN ID = 0x001 + (n x 0x20) + 0x0C

| Source | Destination(s) | Tx Mode | Tx Rate | Data Bytes |
| --- | --- | --- | --- | --- |
| RLEC n | MLEC | Trigger Event | N/A | 8 |

**Byte Layout:**

| Byte | Content |
| --- | --- |
| 0 | Filtered Cell Temp 9 |
| 1 | Filtered Cell Temp 10 |
| 2 | Filtered Cell Temp 11 |
| 3 | Filtered Cell Temp 12 |
| 4 | Max. Filtered Cell Temp |
| 5 | Min. Filtered Cell Temp |
| 6 | Filtered Heater Temp |
| 7 | RLEC Software Build Number |

**Example (RLEC 0):**

| Msg ID | Byte 0 | Byte 1 | Byte 2 | Byte 3 | Byte 4 | Byte 5 | Byte 6 | Byte 7 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0x00D | 0x1F | 0x1D | 0x1E | 0x1E | 0x20 | 0x1D | 0x00 | 0x0C |

*Interpretation:*

- Filtered Cell Temp 9 = 31 degrees C (Note: PDF says 29 degrees C for this example)
- Filtered Cell Temp 10 = 29 degrees C (Note: PDF says 30 degrees C)
- Filtered Cell Temp 11 = 30 degrees C
- Filtered Cell Temp 12 = 30 degrees C (Note: PDF says 29 degrees C)
- Max. Filtered Cell Temp = 32 degrees C
- Min. Filtered Cell Temp = 29 degrees C
- Filtered Heater Temp = 0 degrees C
- RLEC Software Build Number = 12

**Signal Definitions:**

**3.3.2.13.1 -- 3.3.2.13.4 Filtered Cell Temperature 9 -- 12**

- Same format as Temps 1 -- 8. Signed short integer, Range: -128 degrees C to 127 degrees C, Resolution: 1 degree C.

**3.3.2.13.5 Max. Filtered Cell Temperature**

- **Description:** Highest filtered cell temperature for this battery module.
- **Position:** Byte 4
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **Notes:** Provided as a convenience.

**3.3.2.13.6 Min. Filtered Cell Temperature**

- **Description:** Lowest filtered cell temperature for this battery module.
- **Position:** Byte 5
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **Notes:** Provided as a convenience.

**3.3.2.13.7 Filtered Heater Temperature**

- **Position:** Byte 6
- **Format:** Signed short integer
- **Range:** -128 degrees C to 127 degrees C
- **Resolution:** 1 degree C
- **Notes:** Legacy from earlier RLEC hardware design, ignored by MLEC. Should normally be 0.

**3.3.2.13.8 RLEC Software Build Number**

- **Description:** RLEC application software ID number.
- **Position:** Byte 7
- **Format:** Char
- **Expected Value:** 0x0C (Constant)
- **MLEC Processing:** MLEC ignores this value.
- **Notes:** Provided for software identification and debugging purposes. Multiple RLEC software versions may exist in the field.
