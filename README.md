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

A button that tests Tool - car connectivity. Is it connected? 
Live data - A live stream of *all* messages. 
A live data button that checks for all errors
A button that shows BMS and EDL_Data related data (all messages)
A button for PCU related data (msg310, msg311)
A button that shows charge or discharge information from the PCU and BMS. This should be live and refreshing. (msg301, msg302, msg306,)
A "performance" button that shows BMS current, temperature, pcu. This should be a live dashboard and refreshing. (msg301, msg302, msg263)
A button for all warnings that are not errors 
