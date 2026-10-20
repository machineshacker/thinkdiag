# thinkdiag
Terminal user interface diagnostic tool for Ford Think City vehicles.

## Usage

    ./think-diag                      # live: CANable on USB, else ELM327 over Bluetooth
    ./think-diag drivecycle1.trc      # offline analysis / replay of a PCAN .trc trace
    ./think-diag doc/trc              # pick a trace from a folder
    ./think-diag --interface elm327 --port /dev/cu.OBDII
    ./think-diag --interface sim      # simulated car: no adapter needed
    ./think-diag --help

## CAN adapters

- **CANable / CH340 USB-CAN** (preferred): detected automatically by USB VID/PID.
  Both SLCAN and the AA..55 binary protocol are supported (`--baud`, default 2000000).
- **ELM327 Bluetooth**: used automatically when no CANable is plugged in. Pair the
  adapter in your system Bluetooth settings first (PIN is usually 1234 or 0000). On
  macOS it appears as `/dev/cu.OBDII` (or similar), on Linux bind it with
  `rfcomm bind 0 <MAC>` to get `/dev/rfcomm0`. Use `--port` if your adapter's name
  isn't recognised. Only Classic Bluetooth (SPP) adapters are supported, not BLE.
  The ELM327 link is much slower than the car's 500 kbit/s bus, so each view
  narrows the adapter's hardware filter to the frames it needs. The unfiltered
  Live Data view will drop frames.
- **Simulated car** (`--interface sim`): for testing without the car. The CDCM is the
  original firmware (`cdcm/cdcm.hex`) running in the PIC18 emulator from
  `cdcm/analysis/tools`, starting with its PTC "HV missing" fault latched. The BMS is a
  small model that reports PTC Heater Fault (43) and answers the 0x61E reset.

## Trace files

Press **O** (or **LOAD TRACE** at the top of the sidebar) at any time to open the
trace picker. It lists `.trc` files from the current folder, `doc/trc`, and the
folders of recently opened traces (marked ★). It shows each file's recording date,
length and frame count. Type to filter, or paste or drag in a path or folder and
press Enter. Empty recordings are greyed out. **LIVE CAN** switches back to the
adapter.

In trace mode, a timeline at the bottom of the screen controls a single cursor
that every view follows. Tables, Errors, BMS Status and the gauges show the car
as of the cursor, the graphs mark it, and Live Data replays frames as it moves.

| Key | Action |
| --- | --- |
| space | play / pause (Live Data starts playing automatically) |
| ← / → | step 1 s (shift: 10 s) |
| - / + | playback speed 0.25× – 64× |
| home / end | jump to start / end |
| f / F | next / previous fault onset |
| click the bar | seek |

After stopping a recording in Live Data, **REPLAY RECORDING** opens it straight away.

## Views

Connectivity: tool - car connectivity. Is it connected? 
Live data - A live stream of *all* messages; in trace mode it replays the trace from the timeline cursor. Can record a .trc
Car Status: Status of the various car modules (msg440, msg460, msg495, msg4B0, msg353, msg301)
Errors: A live data error checking
Warnings: A button for all warnings that are not errors
BMS status: check and clear hard fault of bms with confirmation. (msg 0x611 to read, )
BMS and EDL_Data: BMS/Battery related data (all messages)
PCU Data: PCU related data (msg310, msg311)
Charge/Discharge: A button that shows charge or discharge information from the PCU and BMS. (msg301, msg302, msg306,311,352, 769, 851) With a graphing option. The time domain of the graph is adjustable using buttons and available messages to graph on the display is user configurable via buttons. 
Performance: shows BMS current, temperature, pcu.  (msg301, msg302, msg263) Gauges for sys_voltage, sys_current, SLI_Voltage, VehicleSpeed. Graphs for sys_voltage, sys_current, SLI_AmbientTemperature, Sys_temp, sys_dod, VehicleSpeed
PowerSteering: Power steering system info (msg115, )
ABS: ABS related system info (msg210, )
TPMS: TPMS related system info (msg344, msg345, msg346, )
RCM: Restraint system info (msg23, msg401, msg402, msg403, msg404, msg405, msg406 )
CDCM: Environmental support. (msg045, msg408, msg409, msg40B, )
  When the CDCM has latched the PTC "HV missing" fault (0x409 PTCHVMissing, 0x045 Terminate
  Fuel, or BMS contactor code 43), a red banner and a RESET CDCM button appear. The reset
  sends 0x776 `03 14 FF 00` (KWP ClearDiagnosticInformation) and waits for the CDCM's
  0x77E `03 54 FF 00` confirmation, then sends the BMS reset 0x61E and waits for the 0x61F
  ack. The warning and button are then cleared. The CDCM only needs power (key in Run, or
  charging). If the fault comes back in Run, the heater still sees no HV: check the PTC HV
  fuse, connector and harness. See `cdcm/docs/CDCM_firmware.md`.