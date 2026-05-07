# thinkdiag
diagnostic tool for ford think city vehicles 

decode         Decode raw .trc file. 
│ faults         Monitor car for hard faults and present active errors. 
│ list-messages  List all messages in the THINKCAN database. 
│ list-signals   List all signals for a specific message. 
│ monitor        Monitor live car messages. 
│ scan           Scan for connected usb-can interfaces.
│ status         Show a summary of the tool's status. 
│ summary        Summarize .trc file. 
│ test           Replay a trace file with timing, simulating live data


The terminal user interface

Connectivity: tool - car connectivity. Is it connected? 
Live data - A live stream of *all* messages. Can pass in a .trc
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
CDCM: Environmental support. (msg408, msg409, msg40B, )