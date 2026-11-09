"""Expose think_diag.sim.SimulatedCarBus over stdin/stdout for web tests.

The simulator runs the real CDCM firmware in the PIC18 emulator plus a BMS
model, so the web reset code can be checked end-to-end against the same
car the TUI tests use.

Protocol, one frame per line, hex:
    stdin:  <id> <data>      frame for the car to receive (e.g. "776 0314ff0000000000")
    stdout: <id> <data>      frame the car sent
Exits when stdin closes.

Usage:
    python web/tools/sim_bridge.py [--healthy]
"""

from __future__ import annotations

import argparse
import sys
import threading

import can

from think_diag.sim import SimulatedCarBus


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--healthy", action="store_true", help="start with the CDCM latch clear")
    args = parser.parse_args()

    bus = SimulatedCarBus(cdcm_latched=not args.healthy)
    done = threading.Event()

    def read_stdin() -> None:
        for line in sys.stdin:
            parts = line.split()
            if len(parts) != 2:
                continue
            bus.send(can.Message(arbitration_id=int(parts[0], 16), data=bytes.fromhex(parts[1]),
                                 is_extended_id=False))
        done.set()

    threading.Thread(target=read_stdin, daemon=True).start()
    print("ready", flush=True)
    try:
        while not done.is_set():
            msg = bus.recv(timeout=0.05)
            if msg is not None:
                print(f"{msg.arbitration_id:x} {bytes(msg.data).hex()}", flush=True)
    except BrokenPipeError:
        pass  # the reader went away
    finally:
        bus.shutdown()


if __name__ == "__main__":
    main()
