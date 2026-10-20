#!/usr/bin/env python3
"""
Runs the original ptc_control routine (@0x1CAE) in the emulator against synthetic
PTC feedback-line waveforms on AN5, to confirm which pulse codes set the
HV-missing EEPROM latch. One emulator call = one 10 ms software-timer tick.
"""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from pic18emu import Emu          # noqa: E402
from pic18dis import load_hex     # noqa: E402

PTC_CONTROL = 0x1CAE
EE_WRITE = 0x0402
ADC_AN5 = 0x060
STATUS_040 = 0x040
FLAGS_09A = 0x09A
PTC_CTRL = 0x09C
PTC_FB = 0x09D


def run(waveform, seconds=6.0, vehicle_run=True, latched=False):
    mem = load_hex(os.path.join(here, "..", "..", "cdcm.hex"))
    e = Emu(mem)
    ee_writes = []

    def hook_ee_write(emu):
        ee_writes.append((emu.ram[0x020], emu.w))
        emu.pc = emu.stack.pop()
    e.hooks[EE_WRITE] = hook_ee_write

    # vehicle state: BMS discharge enabled (Run) -> CDCM forces "Monitor HV"
    if vehicle_run:
        e.ram[STATUS_040] |= 1 << 5
    if latched:
        e.ram[FLAGS_09A] |= 1
    e.ram[0x087] = 2            # opstate Run
    e.ram[0x072] = 50           # BMS DOD 50 %
    e.ram[0x06E] = 0            # knob: no heat requested
    t_ms = 0
    first_latch = None
    steps = int(seconds * 100)
    for i in range(steps):
        level = waveform(t_ms)
        v = 600 if level else 0
        e.ram[ADC_AN5], e.ram[ADC_AN5 + 1] = v & 0xFF, v >> 8
        # tick_service: decrement software timers 0x041..0x054, 1 s pulse
        for a in range(0x041, 0x055):
            if e.ram[a]:
                e.ram[a] -= 1
        if i % 100 == 0:
            e.ram[STATUS_040] |= 1
        else:
            e.ram[STATUS_040] &= ~1
        e.call(PTC_CONTROL)
        if (e.ram[FLAGS_09A] & 1) and first_latch is None:
            first_latch = t_ms
        t_ms += 10
    return {
        "ptc_ctrl": e.ram[PTC_CTRL],
        "ptc_feedback": e.ram[PTC_FB],
        "hv_missing_latch": bool(e.ram[FLAGS_09A] & 1),
        "comm_broken": bool(e.ram[FLAGS_09A] & 2),
        "other_error": bool(e.ram[FLAGS_09A] & 4),
        "ee_writes": ee_writes,
        "latched_at_ms": first_latch,
    }


def pulses(low_ms, high_ms):
    period = low_ms + high_ms
    return lambda t: (t % period) >= low_ms   # low first, then high


CASES = [
    ("400 ms low / 100 ms high (expected: No problem)", pulses(400, 100)),
    ("50 ms low / 50 ms high   (expected: HV missing -> LATCH)", pulses(50, 50)),
    ("200 ms low / 100 ms high (expected: Other failure)", pulses(200, 100)),
    ("50 ms low / 100 ms high  (not a valid code)", pulses(50, 100)),
    ("line stuck low           (expected: comm broken)", lambda t: False),
    ("line stuck high          (expected: comm broken)", lambda t: True),
]

if __name__ == "__main__":
    for name, wf in CASES:
        r = run(wf)
        print("%-58s -> fb=%d latch=%-5s comm_broken=%-5s other=%-5s ee_writes=%s%s" % (
            name, r["ptc_feedback"], r["hv_missing_latch"], r["comm_broken"], r["other_error"],
            r["ee_writes"], (" latched after %d ms" % r["latched_at_ms"]) if r["latched_at_ms"] is not None else ""))
    r = run(pulses(50, 50), vehicle_run=False)
    print("%-58s -> ptc_ctrl=%d latch=%s ee_writes=%s" % (
        "HV-missing code but vehicle NOT in Run/charging", r["ptc_ctrl"], r["hv_missing_latch"], r["ee_writes"]))
