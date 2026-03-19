"""probe command — raw serial diagnostics for unknown USB-CAN adapters."""

import time
from typing import Annotated, Optional

import serial
from serial.tools import list_ports
import typer

from think_diag.can import find_canable_devices, list_serial_devices
from think_diag.commands._common import app, console

# Standard SLCAN initialisation sequence
_SLCAN_INIT = [
    (b"\r",     "reset"),
    (b"C\r",    "close channel"),
    (b"V\r",    "request version"),
    (b"S6\r",   "set 500 kbit/s"),
    (b"O\r",    "open channel"),
]

_SCAN_BAUDS = [9600, 19200, 38400, 57600, 115200, 230400, 500000, 921600, 1_000_000, 2_000_000]


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data) if data else "(nothing)"


def _printable(data: bytes) -> str:
    return "".join(chr(b) if 0x20 <= b < 0x7F else f"\\x{b:02X}" for b in data)


def _pct_ascii(data: bytes) -> float:
    if not data:
        return 0.0
    return 100 * sum(1 for b in data if b <= 0x7F) / len(data)


def _analyse_stream(data: bytes) -> None:
    """Print a protocol diagnosis based on raw captured bytes."""
    if not data:
        return
    non_ascii = sum(1 for b in data if b > 0x7F)
    high = sum(1 for b in data if b >= 0xC0)
    pct_high = 100 * high / len(data)

    console.print(f"\n  [bold]Protocol analysis:[/]")
    console.print(f"    bytes >0x7F : {non_ascii}/{len(data)} ({100*non_ascii/len(data):.0f}%)")
    console.print(f"    bytes >=0xC0: {high}/{len(data)} ({pct_high:.0f}%)")

    if pct_high < 5:
        console.print("    [green]→ Looks like ASCII SLCAN — python-can slcan should work.[/]")
    elif pct_high > 80:
        console.print("    [red]→ Nearly all bytes >=0xC0: NOT ASCII SLCAN.[/]")
        console.print("    [yellow]  Possible causes:[/]")
        console.print("    [yellow]    • Wrong serial baud rate (try --scan-baud)[/]")
        console.print("    [yellow]    • Proprietary binary frame protocol[/]")
        console.print("    [yellow]  python-can's slcan interface will produce no output.[/]")
    else:
        console.print("    [yellow]→ Mixed data — may be binary SLCAN variant or wrong bitrate.[/]")

    if b"\xaa\x55" in data or b"\x55\xaa" in data:
        console.print("    [cyan]  Detected 0xAA55/0x55AA — possible CANalyst-II / ZLG protocol.[/]")


def _get_port_info(port: str) -> dict:
    for info in list_ports.comports():
        if info.device == port:
            return {
                "vid": f"{info.vid:04x}" if info.vid else "????",
                "pid": f"{info.pid:04x}" if info.pid else "????",
                "manufacturer": info.manufacturer or "Unknown",
                "product": info.description or "Unknown",
            }
    return {}


@app.command()
def probe(
    port: Annotated[
        Optional[str],
        typer.Option(help="Serial port to probe (default: auto-detect)"),
    ] = None,
    baud: Annotated[
        int,
        typer.Option("--baud", help="Serial baud rate"),
    ] = 115200,
    listen: Annotated[
        float,
        typer.Option("--listen", help="Seconds to listen for spontaneous output before sending commands"),
    ] = 2.0,
    scan_baud: Annotated[
        bool,
        typer.Option("--scan-baud", help="Try all common baud rates and report which gives ASCII data"),
    ] = False,
):
    """Probe a USB-CAN adapter to identify its serial protocol.

    Opens the raw serial port (bypassing python-can) and:
      1. Shows USB device identification.
      2. Listens for spontaneous output from the device.
      3. Sends standard SLCAN commands and checks if the device responds
         or just streams continuously (ignoring commands).
      4. Analyses whether data looks like ASCII SLCAN or a binary protocol.

    Use --scan-baud to find the correct serial baud rate automatically.
    """
    if port is None:
        devices = list_serial_devices() or find_canable_devices()
        if not devices:
            console.print("[red]  No USB serial devices found.[/]")
            raise typer.Exit(1)
        port = devices[0]["port"]

    # Step 0: USB device identity
    info = _get_port_info(port)
    console.print(f"\n[bold]Device:[/] {port}")
    if info:
        console.print(f"  VID:PID      {info['vid']}:{info['pid']}")
        console.print(f"  Manufacturer {info['manufacturer']}")
        console.print(f"  Product      {info['product']}")
    console.print()

    if scan_baud:
        _scan_baud_rates(port)
        return

    console.print(f"[bold]Probing[/] {port} @ {baud} baud\n")

    try:
        ser = serial.Serial(port, baudrate=baud, timeout=0.2)
    except serial.SerialException as e:
        console.print(f"[red]  Cannot open port: {e}[/]")
        raise typer.Exit(1)

    with ser:
        # Step 1: Spontaneous output
        console.print(f"[bold]Step 1:[/] Listening {listen:.0f} s for spontaneous output …")
        spontaneous = b""
        deadline = time.monotonic() + listen
        while time.monotonic() < deadline:
            spontaneous += ser.read(256)

        if spontaneous:
            console.print(f"  [green]Device sent {len(spontaneous)} bytes unprompted[/]  "
                          f"({len(spontaneous)/listen:.0f} bytes/s)")
            console.print(f"  hex : {_hex(spontaneous[:48])}{'...' if len(spontaneous) > 48 else ''}")
        else:
            console.print("  [dim]No spontaneous output.[/]")

        # Step 2: SLCAN commands — detect whether device responds or just streams
        console.print(f"\n[bold]Step 2:[/] Sending SLCAN commands (checking for real responses vs continuous stream) …\n")

        # Baseline: measure stream rate with no command
        ser.reset_input_buffer()
        time.sleep(0.3)
        baseline = ser.read(512)
        baseline_rate = len(baseline) / 0.3

        cmd_sizes = []
        for cmd, label in _SLCAN_INIT:
            ser.reset_input_buffer()
            ser.write(cmd)
            time.sleep(0.3)
            resp = ser.read(512)
            cmd_sizes.append(len(resp))
            status = "[green]got response[/]" if resp else "[dim]no response[/]"
            console.print(
                f"  {cmd!r:12s} ({label:20s})  →  {status}"
                + (f"  ({len(resp)} bytes)"
                   + (f"\n    hex : {_hex(resp[:32])}{'...' if len(resp) > 32 else ''}"
                      if resp else ""))
            )

        # Diagnose: if every command gets a similar-sized response matching baseline rate,
        # the device is streaming continuously and not responding to commands.
        console.print()
        if baseline_rate > 10 and cmd_sizes:
            expected = baseline_rate * 0.3
            all_similar = all(abs(n - expected) < expected * 0.5 for n in cmd_sizes if n > 0)
            if all_similar:
                console.print("  [red bold]⚠ Device appears to stream data continuously and IGNORE all commands.[/]")
                console.print("  [red]  These are NOT command responses — just background stream data.[/]")
                console.print("  [yellow]  This device does NOT speak SLCAN. It uses a proprietary binary protocol.[/]")
            else:
                console.print("  [green]  Response sizes vary per command — device may be responding to commands.[/]")

        # Step 3: Listen for frames after open
        console.print(f"\n[bold]Step 3:[/] Listening 3 s for data …")
        frames_raw = b""
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            frames_raw += ser.read(256)

        if frames_raw:
            console.print(f"  [green]Received {len(frames_raw)} bytes[/]  ({len(frames_raw)/3:.0f} bytes/s)")
            console.print(f"  hex : {_hex(frames_raw[:64])}{'...' if len(frames_raw) > 64 else ''}")
            _analyse_stream(frames_raw)
        else:
            console.print("  [dim]No data received.[/]")

    console.print("\n[bold]Done.[/]  Share the output above (especially Device/VID:PID) to identify the protocol.")


def _scan_baud_rates(port: str) -> None:
    """Try each common baud rate and report the percentage of ASCII bytes received."""
    console.print(f"[bold]Baud-rate scan[/] — trying {len(_SCAN_BAUDS)} rates, 1 s each …\n")
    results = []
    for b in _SCAN_BAUDS:
        try:
            ser = serial.Serial(port, baudrate=b, timeout=0.1)
        except serial.SerialException:
            results.append((b, None))
            continue
        with ser:
            data = b""
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                data += ser.read(256)
        pct = _pct_ascii(data) if data else None
        results.append((b, (len(data), pct)))

    console.print(f"  {'Baud':>12}  {'Bytes':>6}  {'% ASCII':>8}  Verdict")
    console.print(f"  {'-'*12}  {'-'*6}  {'-'*8}  -------")
    for b, r in results:
        if r is None:
            console.print(f"  {b:>12}  [dim]  (open failed)[/]")
        else:
            n, pct = r
            if pct is None:
                verdict = "[dim]no data[/]"
                pct_str = "   —"
            elif pct > 90:
                verdict = "[green]✓ looks like ASCII SLCAN[/]"
                pct_str = f"{pct:7.0f}%"
            elif pct > 40:
                verdict = "[yellow]? mixed[/]"
                pct_str = f"{pct:7.0f}%"
            else:
                verdict = "[red]✗ binary / wrong rate[/]"
                pct_str = f"{pct:7.0f}%"
            console.print(f"  {b:>12}  {n:>6}  {pct_str}  {verdict}")

    console.print(f"\n  [dim]Re-run probe --baud <rate> with the baud rate that shows highest % ASCII.[/]")
