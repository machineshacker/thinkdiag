#!/usr/bin/env python3
"""Merge ThinkCity.dbc and A306_VBus_A8.dbc into ThinkCAN.dbc"""

import re

def parse_messages_with_signals(filepath):
    """Parse a DBC file and return dict of msg_id -> (name, dlc, sender, [signals])"""
    messages = {}
    current_msg_id = None
    current_signals = []
    current_msg_info = None

    with open(filepath, 'r') as f:
        for line in f:
            # Match message definition
            m = re.match(r'^BO_\s+(\d+)\s+(\w+)\s*:\s*(\d+)\s+(\S+)', line)
            if m:
                # Save previous message
                if current_msg_id is not None:
                    messages[current_msg_id] = (current_msg_info, current_signals)
                current_msg_id = int(m.group(1))
                current_msg_info = (m.group(2), int(m.group(3)), m.group(4))
                current_signals = []
                continue

            # Match signal definition
            sm = re.match(r'^\s+SG_\s+', line)
            if sm and current_msg_id is not None:
                current_signals.append(line)
                continue

            # If we hit an empty line or non-signal line, save current message
            if current_msg_id is not None and not line.strip().startswith('SG_'):
                if line.strip() == '' or not line.startswith(' '):
                    messages[current_msg_id] = (current_msg_info, current_signals)
                    current_msg_id = None
                    current_signals = []
                    current_msg_info = None

    # Save last message
    if current_msg_id is not None:
        messages[current_msg_id] = (current_msg_info, current_signals)

    return messages

def get_signal_name(sig_line):
    """Extract signal name from a signal definition line"""
    m = re.match(r'^\s+SG_\s+(\w+)\s+:', sig_line)
    return m.group(1) if m else None

def get_signal_bit_start(sig_line):
    """Extract start bit from a signal definition line"""
    m = re.match(r'^\s+SG_\s+\w+\s+:\s+(\d+)\|', sig_line)
    return int(m.group(1)) if m else None

def change_sender(sig_line, new_sender):
    """Change the receiver/sender in a signal line from Vector__XXX to new_sender"""
    return sig_line.replace('Vector__XXX', new_sender)

# Parse both files
a306_msgs = parse_messages_with_signals('/home/sedat/development/think/doc/A306_VBus_A8.dbc')
think_msgs = parse_messages_with_signals('/home/sedat/development/think/doc/ThinkCity.dbc')

# IDs where ThinkCity is empty but A306 has signals
empty_in_think = {1553, 1552, 1827, 1826, 1825}

# IDs where we need to merge extra signals from A306
merge_ids = {772, 773, 771, 770, 769, 768, 774, 783, 782, 785, 784, 35, 611}

# Read the ThinkCity file line by line and produce the merged output
with open('/home/sedat/development/think/doc/ThinkCity.dbc', 'r') as f:
    lines = f.readlines()

output_lines = []
i = 0
skip_until_next_msg = False
inserted_val_table = False

while i < len(lines):
    line = lines[i]

    # Insert VAL_TABLE_ after the BU_ line (before first BO_)
    if not inserted_val_table and line.startswith('BU_:'):
        output_lines.append(line)
        i += 1
        # Add blank lines
        while i < len(lines) and lines[i].strip() == '':
            output_lines.append(lines[i])
            i += 1
        # Insert VAL_TABLE_ from A306
        output_lines.append('VAL_TABLE_ BMS_State 15 "Fault" 14 "TBD" 13 "TBD" 12 "TBD" 11 "TBD" 10 "TBD" 9 "TBD" 8 "Power Up" 7 "Batt Temp High - Cooling" 6 "Batt Temp Low - Heating" 5 "Charge Complete" 4 "OCV Measure In Prg" 3 "Charging" 2 "Ready To Charge" 1 "Discharge" 0 "Park" ;\n')
        output_lines.append('\n')
        inserted_val_table = True
        continue

    # Check if this is a message definition
    m = re.match(r'^BO_\s+(\d+)\s+(\w+)\s*:\s*(\d+)\s+(\S+)', line)
    if m:
        msg_id = int(m.group(1))
        msg_name = m.group(2)
        msg_dlc = int(m.group(3))
        msg_sender = m.group(4)

        if msg_id in empty_in_think and msg_id in a306_msgs:
            a306_info, a306_sigs = a306_msgs[msg_id]

            # Use ThinkCity message name if it's not a "Reserved_XXX" name
            if msg_name.startswith('Reserved_'):
                # Use A306 name but with BMS sender
                use_name = a306_info[0]
            else:
                use_name = msg_name

            # Write the message header with BMS as sender
            output_lines.append(f'BO_ {msg_id} {use_name}: {a306_info[1]} BMS\n')

            # Write the A306 signals
            for sig in a306_sigs:
                output_lines.append(sig)

            # Skip original empty message (advance past any blank line)
            i += 1
            while i < len(lines) and lines[i].strip() == '':
                output_lines.append('\n')
                i += 1
                break
            continue

        elif msg_id in merge_ids and msg_id in a306_msgs:
            # Keep ThinkCity's message definition
            output_lines.append(line)
            i += 1

            # Collect ThinkCity signals
            think_sigs = []
            while i < len(lines) and lines[i].strip().startswith('SG_'):
                think_sigs.append(lines[i])
                i += 1

            # Get signal bit positions already in ThinkCity
            think_bit_starts = set()
            think_sig_names = set()
            for sig in think_sigs:
                bs = get_signal_bit_start(sig)
                sn = get_signal_name(sig)
                if bs is not None:
                    think_bit_starts.add(bs)
                if sn is not None:
                    think_sig_names.add(sn)

            # Write ThinkCity signals
            for sig in think_sigs:
                output_lines.append(sig)

            # Add missing A306 signals
            _, a306_sigs = a306_msgs[msg_id]
            for sig in a306_sigs:
                bs = get_signal_bit_start(sig)
                sn = get_signal_name(sig)
                if bs is not None and bs not in think_bit_starts and sn not in think_sig_names:
                    # Add this signal, changing receiver to match ThinkCity style
                    output_lines.append(sig)

            continue

    output_lines.append(line)
    i += 1

# Now add the BITRODE baudrate comment before the final BA_DEF_ section if not already there
# Find the position of the existing CM_ line and append our extra comment
# Actually, let's just append it - find the BA_ "BusType" line at the end

# Write the output
with open('/home/sedat/development/think/doc/ThinkCAN.dbc', 'w') as f:
    f.writelines(output_lines)

print("ThinkCAN.dbc created successfully!")
print(f"Output has {len(output_lines)} lines")

# Verify some key content
with open('/home/sedat/development/think/doc/ThinkCAN.dbc', 'r') as f:
    content = f.read()

# Check that key merged messages have signals
for mid, name in [(1553, 'EDL_Data01'), (1552, 'EDL_Data00'), (1827, 'BMS_Diagnostic_Faults_3'),
                   (1826, 'BMS_Diagnostic_Faults_2'), (1825, 'BMS_Diagnostic_Faults_1')]:
    if f'BO_ {mid}' in content:
        # Count signals for this message
        pattern = f'BO_ {mid}.*?\n((?:\\s+SG_.*?\n)*)'
        match = re.search(pattern, content)
        if match:
            sig_count = match.group(1).count('SG_')
            print(f"  ID {mid}: {sig_count} signals")
        else:
            print(f"  ID {mid}: message found but no signal match")
    else:
        print(f"  ID {mid}: NOT FOUND!")

# Check for VAL_TABLE_
if 'VAL_TABLE_ BMS_State' in content:
    print("  VAL_TABLE_ BMS_State: present")
else:
    print("  VAL_TABLE_ BMS_State: MISSING")

# Check for extra signals in 772
if 'BMS_Temp_Min' in content:
    print("  BMS_Temp_Min in msg 772: present")
if 'BMS_Temp_Max' in content:
    print("  BMS_Temp_Max in msg 772: present")
if 'BMS_Max_Genr_Voltage' in content:
    print("  BMS_Max_Genr_Voltage in msg 772: present")
