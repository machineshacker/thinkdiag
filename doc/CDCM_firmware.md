# Think City CDCM - firmware reverse engineering

Module: CDCM R2.1 board, PIC18F4580 (label "CDCM 0.8.5"), MCP2515, MCZ33879, 25LC640.
Image: `cdcm.hex` (program flash + config + internal data EEPROM).
Firmware identifies itself on CAN as **CDCMSWVersion 0x0F, CDCMHWVersion 0x02** (0x408 bytes 0/1).
This is the PTC-heater generation (the only one that transmits 0x045 CDCM_PTC; traces of
cars with SW 0x08 / 0x0E have no 0x045).

Everything below comes from the disassembly (`analysis/cdcm.lst`). Where a claim was also
checked by running the original code in the emulator (`analysis/tools/pic18emu.py`) it is
marked **[emulated]**. Where it was checked against the CAN traces it is marked **[trace]**.

---

## 1. Why the vehicle faults out with the CDCM connected

**The CDCM has a permanently latched "PTC HV missing" fault stored in its internal data
EEPROM, address 0x0A = 0x01.** On every power-up it reads this byte and immediately reports:

| Frame | Signal | Value sent | Effect |
|---|---|---|---|
| 0x409 CDCM_Error | PTCHVMissing (byte5 bit4) | 1 | DBC: "BMS will open contactors. Service needed." |
| 0x045 CDCM_PTC | PTC_FuelCutOff (byte0 bits 6..5) | 1 "Terminate Fuel" | consumed by BMS and PCU |

The BMS then opens the contactors and reports `BMS_Contactor_Conditions_Code 43 (PTC Heater Fault)`,
which matches every error in `notes.md`. Unplugging the CDCM removes the "Terminate Fuel"
request, which is why the car drives without it.

### How the latch gets set (emulated)

The PTC heater is **not** on CAN. The CDCM drives it with a wired PWM interface:

* **Command:** MCZ33879 output "HeaterEnable" is pulsed with a 1 s period. Duty = `PTCControlStatus x 10 %`
  (1 = "Monitor HV" = 10 %, 2..6 = 1..5 elements = 20..60 %).
* **Feedback:** the heater replies with pulse codes on a feedback line read on **AN5 (RE0)**.
  Low < ~0.65 V (ADC 134), high > ~1.0 V (ADC 202). Each code must be seen **twice in a row**:

| Low time | High time | Meaning (PTCFeedbackStatus) | CDCM reaction |
|---|---|---|---|
| ~400 ms | ~100 ms | 0 No problem | clears PTCOtherError / PTCCommunicationBroken |
| ~200 ms | ~100 ms | 2 Other failure | PTCOtherError = 1, heater off (not latched) |
| **~50 ms** | **~50 ms** | **1 HV missing** | **PTCHVMissing = 1 and EEPROM[0x0A] = 1 (latched forever)** |
| no edge for 2 s (x3) | | 3 Shorted / open line | PTCCommunicationBroken = 1, FuelCutOff = 0 (not latched) |

The decoder only runs while the heater is commanded (PTCControlStatus != 0). **The CDCM forces
"Monitor HV" whenever the BMS reports `sys_dischargeEN` (0x303 byte4 bit2) or
`BatteryChargeEN` (0x305 byte3 bit0)** and no heat is requested. So the heater's HV input is
checked every time the contactors are closed, with no driver input needed. This matches the
Start_attempt trace, where the CDCM shows `ctrl=Monitor HV` during a key-on **[trace]**.

Code: `ptc_control` @0x1CAE, latch write at 0x1DB2..0x1DC2, read-back at 0x1724, 0x045 build at 0x17A2.

### How to clear it

The only write that clears the latch is the CDCM's diagnostic handler (`diag_handler` @0x26E6):

```
vehicle CAN, 500 kbit/s, 11-bit IDs
TX 0x776  03 14 FF 00 00 00 00 00     KWP2000 ClearDiagnosticInformation, all groups
RX 0x77E  03 54 FF 00 00 00 00 00     positive response -> EEPROM[0x0A] = 0, flag cleared in RAM
          03 7F <sid> 22 ...           anything else -> negative response (conditionsNotCorrect)
```

The request must be exactly `03 14 FF 00` (bytes 4..7 are ignored). No session or security
access is needed. The CDCM only needs to be powered (KeyRun or WakeUp), so the contactors can
stay open. Tool: `python analysis/tools/cdcm_tool.py --interface ... --channel ... clear-latch`.

Fallback without CAN: reprogram the internal data EEPROM over ICSP from
`cdcm_tool.py patch-eeprom cdcm.hex out.hex`. That changes only byte 0x0A.

**Before you clear it:** the latch was set because the heater itself reported "HV missing" while
the contactors were closed. After clearing, put the car in Run and watch 0x045/0x409 for ~10 s
(`cdcm_tool.py monitor`). If PTCHVMissing comes back, the heater still sees no HV on its input.
Check the PTC HV fuse, connector and harness, or the heater itself, before trying again. Each
re-latch opens the contactors again.

---

## 2. Hardware map (from TRIS settings and usage)

Clock: config FOSC = HS-PLL. The CAN bit timing and timer reloads only work out with an
**8 MHz crystal -> 32 MHz Fosc** (inferred). The MCP2515 settings imply its own 8 MHz oscillator.

| Pin | Dir | Function |
|---|---|---|
| RA0/AN0 | in | heater knob potentiometer -> HeaterKnobPosition % |
| RA1/AN1 | in | AC pressure sensor signal (ratiometric to AN8) |
| RA2/AN2 | in | evaporator NTC (table @0x27EE, 80.0..-40.0 °C) |
| RA3/AN3 | in | blower switch resistor ladder -> speed 0..4 |
| RA4 | out | condenser fan relay |
| RA5/AN4 | in | KeyRun input (also used as 12 V supply measurement) |
| RB0/INT0 | in | MCP2515 /INT |
| RB1/AN8 | in | 5 V sensor-supply reference |
| RB2/RB3 | | ECAN TX/RX (vehicle CAN) |
| RB4 | out | held high during ECAN init (transceiver standby?) |
| RB5 | out | held high during MCP2515 init (climate transceiver standby?) |
| RB6 | in | factory EOL-test enable (also ICSP PGC) |
| RB7 | out | power hold: set in On/Run/Charge, cleared in Shutdown (also ICSP PGD) |
| RC0, RC1 | out | EOL test outputs / LED |
| RC2 | out | condenser fan PWM (software PWM in TMR0 ISR, 30 ms period) |
| RC3/RC4/RC5/RC7 | | MCP2515 SPI, bit-banged: SCK / MISO / MOSI / /CS |
| RC6 | out | pulsed low before MCP2515 init (reset?) |
| RD0/RD1/RD2 | | second bit-banged SPI bus: SCK / MOSI / MISO |
| RD3 | out | MCZ33879 /CS |
| RD4 | out | 25LC640 /CS (**driver present but never called**) |
| RD5 | out | MCZ33879 enable |
| RD6, RD7 | in | rear / front demist switches (active low) |
| RE0/AN5 | in | **PTC heater feedback line** |
| RE1/AN6 | in | AC request switch |
| RE2/AN7 | in | WakeUp input (12 V supply = min(AN4, AN7)) |

MCZ33879 outputs (`outputs` @0x086; on the wire in 0x408 byte4 with bits 2/4 swapped):
0 RearDemist, 1 HeaterEnable (PTC PWM), 2 FrontDemist2, 3 FrontDemist1, 4 CondenserFan,
5 ForcedBlower, 6 HVRequest, 7 InverterSupply (on when AC present). ForcedBlower and HVRequest
are only driven by the EOL test. Faults from the 33879 SPI response are debounced 5x and
reported as OC/SC in 0x409 bytes 0/1.

### 25LC640 external EEPROM

This firmware **does not use it**. The SPI routines are linked in (0x0BD0..0x0CD4) but have no
callers. Dumping it is not needed for this fault.

---

## 3. Memory map

| Range | Content |
|---|---|
| 0x0000 | `goto 0x7900` (bootloader) |
| 0x0004 | application entry (`goto main`) |
| 0x0008..0x0400 | single ISR (IPEN = 0) |
| 0x0402..0x2811 | application |
| 0x7900..0x7D1F | CCP flash bootloader |
| 0x300000 | config: 00 06 0E 0F 00 80 81 00 0F C0 0F E0 0F 40 (HS-PLL, XINST off, no code protect) |

Internal data EEPROM (256 bytes; the rest are 0xFF):

| Addr | Dump | Use |
|---|---|---|
| 0x0A | **0x01** | **PTC HV-missing latch** (1 = latched) |
| 0xF9 | 0x05 | CCP counter of the last CLEAR_MEMORY |
| 0xFA, 0xFB | FF FF | bootloader request marker; `33 FA` = enter bootloader on next reset |
| 0xFC, 0xFD | 00 00 | reflash start address (lo, hi) |
| 0xFE, 0xFF | 00 80 | reflash length (lo, hi) = 0x8000 |

0xF9..0xFF show this unit was reflashed over CAN in the past.

Flash CRC-32 (equal to `zlib.crc32`, as the firmware's BUILD_CHKSUM computes it **[emulated]**):
0x0000+0x2810 = `68329B5C`, 0x0000+0x8000 = `AA662B5D`.

---

## 4. Software structure

```
main (0x2764):
  hw_init, tmr0_init
  loop:
    int_init, ecan_manager, climcan_manager, vcan_rx_process, climcan_rx_439,
    ccp_handler, adc_scan, inputs_read, tick_service, mcz33879_service,
    ac_pressure_read, analog_inputs, blower_speed_read
    if !mode_flags.NORMAL_RUN: eol_selftest          (first pass decides; normally sets NORMAL_RUN)
    else: ac_compressor_control, ptc_control, ptc_sw_ready_check, diag_handler,
          demist_control, opstate_machine, condenser_fan_control
```

* **ISR:** MCP2515 RX (INT0), TMR0 5 ms tick + condenser-fan PWM, ECAN RX. Received frames are
  matched by ID and copied into 9-byte mailboxes (flag + 8 data bytes) at 0x100..0x186.
* **Timers:** 20 software timers at 0x041..0x054 count down in 10 ms steps. `status_040.TICK_1S`
  pulses once per second.

### CDCMOperationState (`opstate_machine` @0x2292)

| State | Leaves when |
|---|---|
| 0 StartUp | after 100 ms, if KeyRun or WakeUp -> 1 |
| 1 On | !KeyRun -> 3; BMS dischargeEN -> 2; WakeUp && !dischargeEN -> 5 |
| 2 Run | !KeyRun -> 3; !dischargeEN -> 1; PCU DC_DC_Status off -> 4 |
| 4 Limphome | !KeyRun -> 3; !dischargeEN -> 1; DC/DC on -> 2 |
| 5 Charge | !WakeUp -> 3; KeyRun && !BatteryChargeEN -> 2 |
| 3 Shutdown | RB7 (power hold) off -> 0 |

### PTC heater demand (`ptc_control`)

Heat is requested when the knob is >= 29 % (>= 63 % with the AC switch on), with hysteresis.
Elements come from PCU ambient temperature (0x263 byte2): 5 elements above 0 °C; between
-25 °C and 0 °C, 4 elements for the first 60 s and then 5; 4 elements below -25 °C; off at
>= 27.5 °C ambient. Heat is forced off unless all of these hold: opstate Run/Limphome, BMS
DOD < 96 %, blower not off (AN3), BMSPTCReady && VCUPTCReady && PCUPTCReady, no PTC comm/other
error. Then, if the vehicle is in discharge or charge with no heat requested, the CDCM forces
**Monitor HV** (section 1).

Not populated: PTCElectricalPower (0x045 byte1) is never written and is always 0.

### Other functions

* **AC compressor** (`ac_compressor_control` @0x1F40): PI-style loop on evaporator temperature
  vs a knob-derived target, giving 0..100 % demand and InverterSetRpm = demand x 253/256 + 16
  (x60 rpm). Needs AC switch, opstate Run, pressure > 13, DOD < 96 %, inverter not faulted, no
  RCM crash cut-off (0x023). Commands go to the inverter on Climate CAN 0x410.
* **Demist** (`demist_control`): the rear switch toggles rear demist (auto-off after 14 min).
  Front switch: 1st press = FrontDemist1 for 14 min, 2nd press = FrontDemist2 for 4 min,
  3rd press = off. Only in Run with DOD < 96 %.
* **Condenser fan** (`condenser_fan_control`): duty 0..6/6 from AC pressure and vehicle speed.

---

## 5. Vehicle CAN (internal ECAN, 500 kbit/s)

### Received

| ID | DBC name | Used |
|---|---|---|
| 0x023 | RCM_Event | RCM_FuelCutOff == 1 -> compressor off |
| 0x030 | CCP_CDCM_CRO | CCP commands |
| 0x263 | PCU_Information_0 | byte2 ambient temp, byte5 vehicle speed |
| 0x264 | PCU_Information_1 | byte6 bit5 PCUPTCReady |
| 0x301 | BMS_System_Data_0 | bytes4-5 sys_dod / 10 -> DOD % |
| 0x303 | BMS_System_Data_2 | byte4 bit2 **sys_dischargeEN** -> "Run" (1 s timeout) |
| 0x305 | BMS_System_Data_4 | byte3 bit0 BatteryChargeEN; byte7 bit7 BMSPTCReady |
| 0x310 | PCU_Master_Command | byte2 bit1 DC_DC_Status (Run vs Limphome) |
| 0x400 | RAC_HVAC_Functions | stored, **never used** |
| 0x440 | VCU_Status | byte4 bit6 VCUPTCReady |
| 0x776 | Diagnostic_CDCM | diag request (section 1) |
| 0x7C7 | (undocumented) | forwarded 1:1 to Climate CAN |
| 0x139 | (undocumented) | EOL magic `F1 33 98 37 5C A4` |

### Transmitted

| ID | Period | Content |
|---|---|---|
| 0x408 CDCM_Status | 500 ms | SW 0x0F, HW 0x02, opstate + ACPresent, inputs, outputs, evap temp, 12 V, knob |
| 0x409 CDCM_Error | 500 ms | output OC/SC, sensor range errors, **PTC flags**, SW-not-ready flags |
| 0x40B CDCM_ACStatus | 500 ms | inverter set/actual rpm, AC pressure, AC power, fan, error bits |
| 0x045 CDCM_PTC | **100 ms** (DBC says 200) | **PTC_FuelCutOff**, control/feedback status, vent fan **[trace]** |
| 0x77E | on request | diag response |
| 0x031 | on request | CCP DTO |
| 0x7CF | on receipt | Climate CAN 0x7CF forwarded 1:1 |

Bits not in the DBC: 0x409 byte4 bit7 = AC inverter absent (no 0x439 for 5 s). 0x40B byte5:
bit4 = inverter absent, bit5 = AC pressure sensor out of range, bits3..2 = inverter status.

---

## 6. Climate CAN (MCP2515, 500 kbit/s)

A private bus. The only CAN device on it appears to be the AC compressor inverter. See
`analysis/CDCM_ClimateCAN.dbc`.

| ID | Dir | Period | Content |
|---|---|---|---|
| 0x07D | TX | 20 ms | constant `00 00 00 00 00 00 03 42` (keep-alive) |
| 0x410 | TX | 50 ms | byte2 bit6 compressor enable, byte6 set rpm (x60), byte7 = 30 |
| 0x2FE / 0x2FF | TX | 400 ms each, alternating | AC controller debug values |
| 0x7C7 | TX | gateway | from vehicle CAN 0x7C7 |
| 0x439 | RX | | inverter status (byte0 bits1..0), actual rpm (byte1), power (byte2) |
| 0x7CF | RX | gateway | to vehicle CAN 0x7CF |
| 0x174 | RX | | EOL magic `5C A4 37 33 98 F1` |

---

## 7. CCP (CAN Calibration Protocol 2.1)

CRO 0x030, DTO 0x031, station address 0x0000. No session needed beyond CONNECT.

| Cmd | | Notes |
|---|---|---|
| 0x01 CONNECT | | station 0x0000 (bytes 2-3) |
| 0x1B GET_CCP_VERSION | | replies 2.1 |
| 0x17 EXCHANGE_ID | | resource availability = protection = 0x40 (PGM) |
| 0x12 GET_SEED | | resource 0x40, max 10 per power cycle |
| 0x13 UNLOCK | | key = `ccp_seed_to_key(seed)` **[emulated]** |
| 0x02 SET_MTA | | 16-bit address only (bytes 6-7), ext 0 |
| 0x0E BUILD_CHKSUM | | CRC-32 over 16-bit size (bytes 4-5), big-endian result. **No unlock needed**: a read-only way to fingerprint a module's firmware |
| 0x10 CLEAR_MEMORY | | needs unlock, 64-byte aligned. Writes the EEPROM marker and resets into the bootloader |
| 0x07 DISCONNECT, 0x0C SET_S_STATUS | | |
| 0x03 DNLOAD, 0x04 UPLOAD | | error 0x36 (not available): **flash/RAM cannot be read over CCP** |

Seed to key:
```python
crc = 0x984F31D1
for b in seed:                  # 4 bytes as sent in the GET_SEED DTO
    crc ^= b
    for _ in range(8):
        crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
key = (crc ^ 0xA32DFE41).to_bytes(4, "big")
```

**Bootloader** (0x7900): runs only if EEPROM 0xFA/0xFB = `33 FA`. It speaks a CCP subset on the
same IDs (CONNECT, EXCHANGE_ID, GET_CCP_VERSION, SET_MTA, CLEAR_MEMORY, PROGRAM_6, PROGRAM; a
PROGRAM with size 0 ends the session). There is no security in the bootloader itself. On entry
it first erases the range stored in EEPROM 0xFC..0xFF. It refuses to erase at or above 0x7900,
keeps `goto 0x7900` at the reset vector, and **has no timeout**: it waits for CCP until a
PROGRAM with size 0. The marker is cleared only after that, so a power loss mid-flash re-enters
the bootloader on the next boot. Together these make CAN reflashing fairly recoverable.

---

## 8. Factory end-of-line test

`eol_selftest` @0x0CD6 runs only if **RB6 is high and** both magic frames arrive within 500 ms
of power-up: 0x139 `F1 33 98 37 5C A4` on vehicle CAN and 0x174 `5C A4 37 33 98 F1` on Climate
CAN. It then steps through 22 states that check ADC windows and drive outputs. In a vehicle,
NORMAL_RUN is set on the first pass.

---

## 9. Files

| Path | What |
|---|---|
| `analysis/cdcm.lst` | full annotated disassembly (regenerate after editing symbols) |
| `analysis/symbols.txt` | names/comments for code, RAM, bits. Edit this to improve the listing |
| `analysis/xref.json` | functions, callers, RAM cross references |
| `analysis/CDCM_ClimateCAN.dbc` | private-bus DBC |
| `analysis/tools/pic18dis.py` | PIC18 disassembler (recursive descent + BSR dataflow) |
| `analysis/tools/pic18emu.py` | PIC18 emulator. Running it re-verifies the seed/key, CRC and NTC ports |
| `analysis/tools/test_ptc_feedback.py` | runs the original `ptc_control` against feedback waveforms |
| `analysis/tools/cdcm_tool.py` | service tool: `monitor`, `clear-latch`, `verify`, `ccp-key`, `patch-eeprom` |
| `analysis/tools/trc.py` | PCAN-View .trc reader / stats |

Regenerate the listing:
```
cd analysis
python tools/pic18dis.py ../cdcm.hex symbols.txt cdcm.lst --json xref.json
```

## 10. Open questions

* Physical identity of RB4 / RB5 / RC6 (transceiver standby / MCP reset are guesses), and the
  exact AN5 circuit to the heater. Confirm with the board.
* What the BMS does with `PTC_FuelCutOff = 0` (comm broken). The DBC only documents the
  contactor-open behaviour for HV missing.
* `Remote_Comm_Fault` in EDL_Data00 is not produced by anything in this firmware. It is probably
  a BMS-side consequence; not verified.
* Climate CAN 0x07D / 0x410 byte meanings beyond those listed, and the inverter's diagnostic
  protocol on 0x7C7/0x7CF.
