# thinkdiag
diagnostic tool for ford think city vehicles 


status         Show a summary of the tool's status. 
│ scan           Scan for connected usb-can interfaces. 
│ monitor        Monitor live car messages. call --.trc to generate .trc file
│ decode         Decode raw .trc file.  
│ summary        Summarize .trc file.
│ test           Replay a trace file with timing, simulating live data. 
│ faults         Monitor car for hard faults and present active errors. 
│ list-messages  List all messages in the THINKCAN database. call --hide-reserved to hide reserved msg.
│ list-signals   List all signals for a specific message.      
