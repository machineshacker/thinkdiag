"""think-diag entry point — launches the terminal user interface."""

import argparse
from pathlib import Path

from think_diag import __version__
from think_diag.can import INTERFACES
from think_diag.elm327 import ELM327_DEFAULT_BAUD


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="think-diag",
        description="Terminal diagnostic tool for the Ford Think City electric vehicle.",
    )
    parser.add_argument(
        "trc_file",
        nargs="?",
        type=Path,
        help="Path to a .trc trace file, or a folder to pick one from "
        "(omit for live CAN mode)",
    )
    parser.add_argument(
        "--dbc", help="Path to DBC file (default: auto-detect ThinkCAN.dbc)"
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=2_000_000,
        help="Serial baud rate for the CANable/SLCAN adapter (default: 2000000)",
    )
    parser.add_argument(
        "--interface",
        choices=INTERFACES,
        default="auto",
        help="CAN adapter: auto (CANable, else ELM327 Bluetooth), canable, elm327, "
        "or sim (simulated car with the emulated CDCM firmware, for testing)",
    )
    parser.add_argument(
        "--port",
        help="Serial port of the adapter, e.g. /dev/cu.OBDII or /dev/rfcomm0 "
        "(default: auto-detect)",
    )
    parser.add_argument(
        "--elm-baud",
        type=int,
        default=ELM327_DEFAULT_BAUD,
        help=f"Serial baud rate for a USB ELM327 adapter (default: {ELM327_DEFAULT_BAUD}; "
        "ignored by Bluetooth)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.trc_file is not None and not args.trc_file.exists():
        parser.error(f"trace file or folder not found: {args.trc_file}")

    from think_diag.tui import run_tui

    trace = args.trc_file
    is_dir = trace is not None and trace.is_dir()
    run_tui(
        dbc_path=args.dbc,
        trc_path=str(trace) if trace is not None and not is_dir else None,
        tty_baudrate=args.baud,
        interface=args.interface,
        port=args.port,
        elm_baudrate=args.elm_baud,
        trace_dir=str(trace) if is_dir else None,
    )


if __name__ == "__main__":
    main()
