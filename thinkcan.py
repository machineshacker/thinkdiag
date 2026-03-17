#!/usr/bin/env python3
"""
ThinkCAN - CAN bus trace decoder for Think City EV


Reads PCAN-View .trc trace files and decodes CAN messages
using the ThinkCAN.dbc database.

Usage:
    python3 thinkcan.py <trace_file.trc> [options]

Examples:
    python3 thinkcan.py doc/trc/210906\ 22.00\ charging.trc
    python3 thinkcan.py doc/trc/Start_attempt_06112023.trc --filter 769,770,771
    python3 thinkcan.py doc/trc/Start_attempt_06112023.trc --filter-name BMS
    python3 thinkcan.py doc/trc/Start_attempt_06112023.trc --summary
    python3 thinkcan.py doc/trc/Start_attempt_06112023.trc --live
"""

import argparse
import os
import re
import sys
import time

import cantools




# ANSI color codes
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    BG_RED = "\033[41m"


def find_dbc():
    """Find the ThinkCAN.dbc file relative to this script."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(script_dir, "doc", "ThinkCAN.dbc"),
        os.path.join(script_dir, "ThinkCAN.dbc"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def parse_trc_line(line):
    """
    Parse a single PCAN-View .trc v1.1 line.
    Returns (msg_num, time_ms, direction, can_id, dlc, data_bytes) or None.
    """
    line = line.strip()
    if not line or line.startswith(";"):
        return None

    # Format: "  1)    5.0  Rx   0202  8  00 00 00 00 00 00 00 00"
    m = re.match(
        r"\s*(\d+)\)\s+([\d.]+)\s+(Rx|Tx)\s+([0-9A-Fa-f]+)\s+(\d+)\s+((?:[0-9A-Fa-f]{2}\s*)*)",
        line,
    )
    if not m:
        return None

    msg_num = int(m.group(1))
    time_ms = float(m.group(2))
    direction = m.group(3)
    can_id = int(m.group(4), 16)
    dlc = int(m.group(5))
    data_hex = m.group(6).strip().split()
    data_bytes = bytes(int(b, 16) for b in data_hex)

    return (msg_num, time_ms, direction, can_id, dlc, data_bytes)


def format_signal_value(name, value, unit):
    """Format a decoded signal value with color."""
    if isinstance(value, float):
        if value == int(value):
            val_str = f"{int(value)}"
        else:
            val_str = f"{value:.4g}"
    else:
        val_str = str(value)

    unit_str = f" {unit}" if unit else ""
    return f"  {C.CYAN}{name}{C.RESET}: {C.WHITE}{val_str}{unit_str}{C.RESET}"


def decode_and_print(db, can_id, data, time_ms, msg_num, show_raw=False):
    """Decode a CAN message and print it."""
    try:
        msg = db.get_message_by_frame_id(can_id)
    except KeyError:
        if show_raw:
            hex_data = " ".join(f"{b:02X}" for b in data)
            print(
                f"  {C.DIM}{msg_num:>6}  {time_ms:>10.1f}ms  "
                f"0x{can_id:03X} ({can_id:>4})  [{hex_data}]  "
                f"UNKNOWN{C.RESET}"
            )
        return False

    # Decode signals
    try:
        decoded = msg.decode(data, decode_choices=True, scaling=True)
    except Exception as e:
        hex_data = " ".join(f"{b:02X}" for b in data)
        print(
            f"  {C.RED}{msg_num:>6}  {time_ms:>10.1f}ms  "
            f"{msg.name} (0x{can_id:03X})  [{hex_data}]  "
            f"DECODE ERROR: {e}{C.RESET}"
        )
        return False

    if not decoded:
        return False

    # Print message header
    hex_data = " ".join(f"{b:02X}" for b in data)
    print(
        f"{C.BOLD}{C.GREEN}{msg_num:>6}{C.RESET}  "
        f"{C.DIM}{time_ms:>10.1f}ms{C.RESET}  "
        f"{C.BOLD}{C.YELLOW}{msg.name}{C.RESET} "
        f"{C.DIM}(0x{can_id:03X}){C.RESET}  "
        f"{C.DIM}[{hex_data}]{C.RESET}"
    )

    # Print decoded signals
    for sig_name, sig_value in sorted(decoded.items()):
        sig_def = msg.get_signal_by_name(sig_name)
        unit = sig_def.unit if sig_def else ""
        print(format_signal_value(sig_name, sig_value, unit))

    return True


def print_summary(db, trc_path):
    """Print a summary of all messages found in the trace."""
    msg_counts = {}
    msg_first_data = {}
    total_lines = 0

    with open(trc_path, "r") as f:
        for line in f:
            parsed = parse_trc_line(line)
            if parsed is None:
                continue
            msg_num, time_ms, direction, can_id, dlc, data = parsed
            total_lines += 1

            if can_id not in msg_counts:
                msg_counts[can_id] = 0
                msg_first_data[can_id] = (data, time_ms)
            msg_counts[can_id] += 1

    # Print header
    trc_name = os.path.basename(trc_path)
    print(f"\n{C.BOLD}{'=' * 80}{C.RESET}")
    print(f"{C.BOLD}  Trace Summary: {C.CYAN}{trc_name}{C.RESET}")
    print(f"{C.BOLD}{'=' * 80}{C.RESET}")
    print(f"  Total messages: {total_lines}")
    print(f"  Unique CAN IDs: {len(msg_counts)}")
    print()

    # Table header
    print(
        f"  {C.BOLD}{'ID (hex)':>10}  {'ID (dec)':>8}  {'Count':>7}  "
        f"{'Message Name':<40}  {'Sender':<10}{C.RESET}"
    )
    print(f"  {'-' * 85}")

    for can_id in sorted(msg_counts.keys()):
        count = msg_counts[can_id]
        try:
            msg = db.get_message_by_frame_id(can_id)
            name = msg.name
            sender = msg.senders[0] if msg.senders else "?"
            color = C.GREEN
        except KeyError:
            name = "-- unknown --"
            sender = "?"
            color = C.DIM

        print(
            f"  {color}0x{can_id:03X}{C.RESET}      "
            f"{can_id:>5}   {count:>6}x  "
            f"{color}{name:<40}{C.RESET}  {C.DIM}{sender}{C.RESET}"
        )

    print()

    # Decode first instance of each known message
    print(f"{C.BOLD}  First decoded values per message:{C.RESET}")
    print(f"  {'-' * 85}")

    for can_id in sorted(msg_counts.keys()):
        try:
            msg = db.get_message_by_frame_id(can_id)
        except KeyError:
            continue

        data, time_ms = msg_first_data[can_id]
        try:
            decoded = msg.decode(data, decode_choices=True, scaling=True)
        except Exception:
            continue

        if not decoded:
            continue

        # Skip if all zeros
        if all(v == 0 for v in decoded.values() if isinstance(v, (int, float))):
            continue

        print(
            f"\n  {C.BOLD}{C.YELLOW}{msg.name}{C.RESET} "
            f"{C.DIM}(0x{can_id:03X}) @ {time_ms:.1f}ms{C.RESET}"
        )
        for sig_name, sig_value in sorted(decoded.items()):
            if isinstance(sig_value, (int, float)) and sig_value == 0:
                continue
            sig_def = msg.get_signal_by_name(sig_name)
            unit = sig_def.unit if sig_def else ""
            print(format_signal_value(sig_name, sig_value, unit))

    print()


def run_live(db, trc_path, filter_ids=None, filter_name=None, speed=1.0):
    """Replay trace file with timing, simulating live data."""
    print(f"\n{C.BOLD}{C.GREEN}  LIVE REPLAY{C.RESET} - {os.path.basename(trc_path)}")
    print(f"  Speed: {speed}x  |  Press Ctrl+C to stop\n")

    last_time = 0.0
    decoded_count = 0

    try:
        with open(trc_path, "r") as f:
            for line in f:
                parsed = parse_trc_line(line)
                if parsed is None:
                    continue

                msg_num, time_ms, direction, can_id, dlc, data = parsed

                # Apply filters
                if filter_ids and can_id not in filter_ids:
                    continue
                if filter_name:
                    try:
                        msg = db.get_message_by_frame_id(can_id)
                        if filter_name.lower() not in msg.name.lower():
                            continue
                    except KeyError:
                        continue

                # Simulate timing
                if last_time > 0:
                    delay = (time_ms - last_time) / 1000.0 / speed
                    if delay > 0:
                        time.sleep(min(delay, 2.0))  # Cap at 2s
                last_time = time_ms

                if decode_and_print(db, can_id, data, time_ms, msg_num):
                    decoded_count += 1
                    print()

    except KeyboardInterrupt:
        print(f"\n{C.BOLD}  Stopped. {decoded_count} messages decoded.{C.RESET}\n")


def run_decode(db, trc_path, filter_ids=None, filter_name=None, show_raw=False,
               limit=None):
    """Decode all messages in trace file."""
    trc_name = os.path.basename(trc_path)
    print(f"\n{C.BOLD}{'=' * 80}{C.RESET}")
    print(f"{C.BOLD}  Decoding: {C.CYAN}{trc_name}{C.RESET}")
    print(f"{C.BOLD}{'=' * 80}{C.RESET}\n")

    decoded_count = 0
    skipped_count = 0

    with open(trc_path, "r") as f:
        for line in f:
            parsed = parse_trc_line(line)
            if parsed is None:
                continue

            msg_num, time_ms, direction, can_id, dlc, data = parsed

            # Apply filters
            if filter_ids and can_id not in filter_ids:
                skipped_count += 1
                continue
            if filter_name:
                try:
                    msg = db.get_message_by_frame_id(can_id)
                    if filter_name.lower() not in msg.name.lower():
                        skipped_count += 1
                        continue
                except KeyError:
                    skipped_count += 1
                    continue

            if decode_and_print(db, can_id, data, time_ms, msg_num, show_raw):
                decoded_count += 1
                print()

            if limit and decoded_count >= limit:
                break

    print(
        f"{C.DIM}  --- {decoded_count} messages decoded"
        f"{f', {skipped_count} filtered out' if skipped_count else ''} ---{C.RESET}\n"
    )


def list_messages(db):
    """List all messages in the DBC database."""
    print(f"\n{C.BOLD}  ThinkCAN.dbc Message Database{C.RESET}")
    print(f"  {'=' * 75}\n")
    print(
        f"  {C.BOLD}{'ID (hex)':>10}  {'ID (dec)':>8}  "
        f"{'Message Name':<40}  {'DLC':>3}  {'Signals':>7}{C.RESET}"
    )
    print(f"  {'-' * 75}")

    msgs = sorted(db.messages, key=lambda m: m.frame_id)
    for msg in msgs:
        sig_count = len(msg.signals)
        if sig_count == 0:
            color = C.DIM
        else:
            color = C.GREEN

        print(
            f"  {color}0x{msg.frame_id:03X}{C.RESET}      "
            f"{msg.frame_id:>5}   "
            f"{color}{msg.name:<40}{C.RESET}  {msg.length:>3}  {sig_count:>7}"
        )

    print(f"\n  {len(msgs)} messages total\n")


def list_signals(db, msg_identifier):
    """List all signals for a specific message."""
    # Try to find by name or ID
    msg = None
    try:
        msg_id = int(msg_identifier, 0)  # supports 0x hex prefix
        msg = db.get_message_by_frame_id(msg_id)
    except (ValueError, KeyError):
        pass

    if msg is None:
        for m in db.messages:
            if msg_identifier.lower() in m.name.lower():
                msg = m
                break

    if msg is None:
        print(f"{C.RED}  Message '{msg_identifier}' not found.{C.RESET}")
        return

    print(
        f"\n{C.BOLD}  {msg.name}{C.RESET} "
        f"{C.DIM}(0x{msg.frame_id:03X} / {msg.frame_id}) "
        f"DLC={msg.length}{C.RESET}\n"
    )
    print(
        f"  {C.BOLD}{'Signal':<40} {'Start':>5} {'Len':>4} "
        f"{'Factor':>10} {'Offset':>8} {'Unit':<12} {'Range'}{C.RESET}"
    )
    print(f"  {'-' * 100}")

    for sig in sorted(msg.signals, key=lambda s: s.start):
        factor = sig.scale if sig.scale != 1 else "-"
        offset = sig.offset if sig.offset != 0 else "-"
        unit = sig.unit or "-"
        rng = f"[{sig.minimum}|{sig.maximum}]" if sig.minimum != sig.maximum else "-"

        print(
            f"  {C.CYAN}{sig.name:<40}{C.RESET} "
            f"{sig.start:>5} {sig.length:>4} "
            f"{str(factor):>10} {str(offset):>8} "
            f"{unit:<12} {rng}"
        )

    print()


def main():
    parser = argparse.ArgumentParser(
        description="ThinkCAN - CAN trace decoder for Think City EV",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  %(prog)s trace.trc                        Decode all known messages
  %(prog)s trace.trc --summary              Show message summary
  %(prog)s trace.trc --live                 Replay with timing
  %(prog)s trace.trc --live --speed 10      Replay at 10x speed
  %(prog)s trace.trc --filter 769,770,771   Filter by decimal CAN ID
  %(prog)s trace.trc --filter 0x301,0x302   Filter by hex CAN ID
  %(prog)s trace.trc --filter-name BMS      Filter by message name
  %(prog)s --list-messages                  Show all DBC messages
  %(prog)s --list-signals 0x301             Show signals for a message
  %(prog)s --list-signals BMS_System_Data   Show signals by name
        """,
    )

    parser.add_argument("trc_file", nargs="?", help="Path to .trc trace file")
    parser.add_argument(
        "--dbc", default=None, help="Path to DBC file (default: auto-detect ThinkCAN.dbc)"
    )
    parser.add_argument(
        "--summary", action="store_true", help="Print summary of messages in trace"
    )
    parser.add_argument(
        "--live", action="store_true", help="Replay trace with real timing"
    )
    parser.add_argument(
        "--speed", type=float, default=1.0, help="Replay speed multiplier (default: 1.0)"
    )
    parser.add_argument(
        "--filter",
        type=str,
        default=None,
        help="Comma-separated CAN IDs to show (decimal or 0x hex)",
    )
    parser.add_argument(
        "--filter-name",
        type=str,
        default=None,
        help="Filter messages by name (substring match)",
    )
    parser.add_argument(
        "--raw", action="store_true", help="Show unknown/undecodable messages too"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Max number of decoded messages to show"
    )
    parser.add_argument(
        "--list-messages", action="store_true", help="List all messages in the DBC"
    )
    parser.add_argument(
        "--list-signals", type=str, default=None,
        help="List signals for a message (by name or ID)",
    )

    args = parser.parse_args()

    # Find DBC
    dbc_path = args.dbc or find_dbc()
    if dbc_path is None:
        print(f"{C.RED}Error: Cannot find ThinkCAN.dbc. Use --dbc to specify path.{C.RESET}")
        sys.exit(1)

    # Load DBC
    try:
        db = cantools.database.load_file(dbc_path, strict=False)
    except Exception as e:
        print(f"{C.RED}Error loading DBC: {e}{C.RESET}")
        sys.exit(1)

    print(f"{C.DIM}  Loaded {len(db.messages)} messages from {os.path.basename(dbc_path)}{C.RESET}")

    # Handle list commands (no trace file needed)
    if args.list_messages:
        list_messages(db)
        return

    if args.list_signals:
        list_signals(db, args.list_signals)
        return

    # Trace file required from here
    if not args.trc_file:
        parser.print_help()
        sys.exit(1)

    if not os.path.exists(args.trc_file):
        print(f"{C.RED}Error: File not found: {args.trc_file}{C.RESET}")
        sys.exit(1)

    # Parse filter IDs
    filter_ids = None
    if args.filter:
        filter_ids = set()
        for id_str in args.filter.split(","):
            id_str = id_str.strip()
            filter_ids.add(int(id_str, 0))

    # Run selected mode
    if args.summary:
        print_summary(db, args.trc_file)
    elif args.live:
        run_live(db, args.trc_file, filter_ids, args.filter_name, args.speed)
    else:
        run_decode(db, args.trc_file, filter_ids, args.filter_name, args.raw, args.limit)


if __name__ == "__main__":
    main()
