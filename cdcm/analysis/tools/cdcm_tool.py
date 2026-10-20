#!/usr/bin/env python3
"""
CDCM (Think City climate module) service tool - derived from firmware reverse engineering
of CDCM SW version 0x0F (label "CDCM 0.8.5"). See docs/CDCM_firmware.md.

Bus access uses python-can, same as cannerpy. Examples:

  # watch what the CDCM reports, decoded, including the HV-missing latch
  python cdcm_tool.py --interface seeedstudio --channel /dev/tty.usbserial-10 monitor

  # clear the latched PTCHVMissing fault (EEPROM 0x0A) - KWP ClearDiagnosticInformation
  python cdcm_tool.py --interface seeedstudio --channel /dev/tty.usbserial-10 clear-latch

  # check that a module's flash matches a known image via CCP BUILD_CHKSUM (read-only)
  python cdcm_tool.py ... verify ../cdcm.hex

  # offline helpers
  python cdcm_tool.py ccp-key 12345678
  python cdcm_tool.py patch-eeprom ../cdcm.hex cdcm_eeprom_cleared.hex
"""
import argparse
import sys
import time
import zlib

DIAG_REQ_ID = 0x776      # Diagnostic_CDCM
DIAG_RESP_ID = 0x77E     # CDCM_Diagnostic
CCP_CRO_ID = 0x030
CCP_DTO_ID = 0x031

EE_LATCH_ADDR = 0x0A     # internal data EEPROM byte holding the PTCHVMissing latch


# ---------------------------------------------------------------------------
# Algorithms ported from firmware (verified against the original code with
# tools/pic18emu.py)
# ---------------------------------------------------------------------------

def ccp_seed_to_key(seed: bytes) -> bytes:
    """CCP UNLOCK key for resource PGM (0x40). Firmware routine @0x0FB2."""
    crc = 0x984F31D1
    for b in seed[:4]:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    crc ^= 0xA32DFE41
    return crc.to_bytes(4, "big")


def load_hex(path):
    mem = {}
    base = 0
    for line in open(path):
        line = line.strip()
        if not line.startswith(":"):
            continue
        n, a, t = int(line[1:3], 16), int(line[3:7], 16), int(line[7:9], 16)
        data = bytes.fromhex(line[9:9 + 2 * n])
        if t == 4:
            base = int(line[9:13], 16) << 16
        elif t == 0:
            for i, x in enumerate(data):
                mem[base + a + i] = x
    return mem


# ---------------------------------------------------------------------------
# Frame decoding (bit positions from ThinkCity.dbc, behaviour from firmware)
# ---------------------------------------------------------------------------

OPSTATE = {0: "StartUp", 1: "On", 2: "Run", 3: "Shutdown", 4: "Limphome", 5: "Charge"}
FUELCUT = {0: "Comm broken with PTC", 1: "TERMINATE FUEL (BMS opens contactors)", 2: "Normal", 3: "?"}
PTCCTRL = {0: "Off", 1: "Monitor HV", 2: "1 element", 3: "2 elements", 4: "3 elements",
           5: "4 elements", 6: "5 elements"}
PTCFB = {0: "No problem", 1: "HV missing", 2: "Other failure", 3: "Line shorted/open"}
OUTPUT_NAMES = ["RearDemist", "HeaterEnable", "CondenserFan", "FrontDemist1",
                "FrontDemist2", "ForcedBlower", "HVRequest", "InverterSupply"]


def bits_on(byte, names):
    return [n for i, n in enumerate(names) if byte & (1 << i)]


def decode_frame(cid, d):
    d = bytes(d) + bytes(8 - len(d))
    if cid == 0x408:
        return ("CDCM_Status  SW=0x%02X HW=0x%02X state=%s AC=%d 12V=%.1fV knob=%d%% evap=%.1fC "
                "inputs=%02X outputs=[%s]" % (
                    d[0], d[1], OPSTATE.get(d[2] & 0x0F, d[2] & 0x0F), d[2] >> 7, d[6] / 10, d[7],
                    (d[5] - 256 if d[5] > 127 else d[5]) * 0.8, d[3],
                    ",".join(bits_on(d[4], OUTPUT_NAMES))))
    if cid == 0x409:
        flags = []
        if d[5] & 0x10:
            flags.append("PTCHVMissing(LATCHED in EEPROM 0x0A)")
        if d[5] & 0x08:
            flags.append("PTCCommunicationBroken")
        if d[5] & 0x04:
            flags.append("PTCOtherError")
        if d[5] & 0x20:
            flags.append("BMSSWNotReady")
        if d[5] & 0x40:
            flags.append("VCUSWNotReady")
        if d[5] & 0x80:
            flags.append("PCUSWNotReady")
        oc = bits_on(d[0], OUTPUT_NAMES)
        sc = bits_on(d[1], OUTPUT_NAMES)
        b2 = []
        for bit, n in ((0, "EvapSensorLow"), (1, "EvapSensorHigh"), (2, "KnobLow"), (3, "KnobHigh")):
            if d[2] & (1 << bit):
                b2.append(n)
        return "CDCM_Error   %s OC=[%s] SC=[%s] %s" % (
            " ".join(flags) or "no PTC flags", ",".join(oc), ",".join(sc), " ".join(b2))
    if cid == 0x045:
        fc = (d[0] >> 5) & 3
        return "CDCM_PTC     FuelCutOff=%d %s ctrl=%s fb=%s heater=%d fan=%d" % (
            fc, FUELCUT[fc], PTCCTRL.get((d[2] >> 1) & 7, "?"), PTCFB.get(d[3] >> 5, "?"),
            d[2] >> 7, (d[2] >> 4) & 7)
    if cid == 0x40B:
        return "CDCM_ACStatus setRpm=%d actRpm=%d pressRaw=%d power=%.1fkW fan=%d flags=%02X" % (
            d[0] * 60, d[1] * 60, d[2], d[3] / 10, d[4] & 0x0F, d[5])
    if cid == DIAG_RESP_ID:
        return "CDCM_Diag    %s" % d.hex(" ").upper()
    if cid == CCP_DTO_ID:
        return "CCP DTO      %s" % d.hex(" ").upper()
    if cid == 0x7CF:
        return "Climate diag response (gatewayed) %s" % d.hex(" ").upper()
    return None


# ---------------------------------------------------------------------------
# CAN helpers
# ---------------------------------------------------------------------------

def open_bus(args):
    try:
        import can
    except ImportError:
        sys.exit("python-can is required: pip install python-can")
    kw = {"interface": args.interface, "channel": args.channel, "bitrate": args.bitrate}
    return can, can.interface.Bus(**kw)


def send(can, bus, cid, data):
    data = bytes(data) + bytes(8 - len(data))
    bus.send(can.Message(arbitration_id=cid, data=data, is_extended_id=False))


def wait_for(bus, cid, timeout, pred=None):
    end = time.time() + timeout
    while time.time() < end:
        msg = bus.recv(timeout=max(0.0, end - time.time()))
        if msg and msg.arbitration_id == cid and not msg.is_extended_id:
            if pred is None or pred(msg.data):
                return bytes(msg.data)
    return None


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_monitor(args):
    can, bus = open_bus(args)
    ids = {0x408, 0x409, 0x40B, 0x045, DIAG_RESP_ID, CCP_DTO_ID, 0x7CF}
    last = {}
    with bus:
        print("Listening for CDCM frames (Ctrl+C to stop)...")
        try:
            for msg in bus:
                if msg.arbitration_id not in ids:
                    continue
                if args.changes and last.get(msg.arbitration_id) == bytes(msg.data):
                    continue
                last[msg.arbitration_id] = bytes(msg.data)
                print("%10.3f %03X %-24s %s" % (msg.timestamp, msg.arbitration_id,
                                                bytes(msg.data).hex(" ").upper(),
                                                decode_frame(msg.arbitration_id, msg.data)))
        except KeyboardInterrupt:
            pass


def cmd_clear_latch(args):
    can, bus = open_bus(args)
    with bus:
        # show state before
        before = wait_for(bus, 0x409, 2.0)
        if before is None:
            print("WARNING: no CDCM_Error (0x409) seen in 2 s - is the CDCM powered (KeyRun or WakeUp)?")
        else:
            print("before: %s" % decode_frame(0x409, before))
        print("TX %03X 03 14 FF 00 00 00 00 00  (ClearDiagnosticInformation, all groups)" % DIAG_REQ_ID)
        send(can, bus, DIAG_REQ_ID, [0x03, 0x14, 0xFF, 0x00])
        resp = wait_for(bus, DIAG_RESP_ID, 2.0)
        if resp is None:
            print("no response on 0x%03X" % DIAG_RESP_ID)
            return 1
        print("RX %03X %s" % (DIAG_RESP_ID, resp.hex(" ").upper()))
        if resp[:4] == bytes([0x03, 0x54, 0xFF, 0x00]):
            print("positive response: EEPROM latch cleared")
        elif resp[1] == 0x7F:
            print("negative response 0x%02X (request was not exactly 03 14 FF 00, or a clear was pending)" % resp[3])
            return 1
        after = wait_for(bus, 0x409, 2.0)
        if after is not None:
            print("after:  %s" % decode_frame(0x409, after))
        ptc = wait_for(bus, 0x045, 1.0)
        if ptc is not None:
            print("        %s" % decode_frame(0x045, ptc))
    print("\nNOTE: if the PTC heater reports 'HV missing' again while the vehicle is in Run/charging "
          "(the CDCM polls it in 'Monitor HV' mode), the latch will be set again within seconds. "
          "Check the PTC HV supply/fuse if it comes back.")
    return 0


class CCP:
    def __init__(self, can, bus):
        self.can, self.bus, self.ctr = can, bus, 0

    def cmd(self, code, params=b"", timeout=1.0):
        self.ctr = (self.ctr + 1) & 0xFF
        send(self.can, self.bus, CCP_CRO_ID, bytes([code, self.ctr]) + bytes(params))
        r = wait_for(self.bus, CCP_DTO_ID, timeout, lambda d: d[0] == 0xFF and d[2] == self.ctr)
        if r is None:
            raise RuntimeError("CCP: no DTO for command 0x%02X" % code)
        if r[1] != 0:
            raise RuntimeError("CCP: command 0x%02X error 0x%02X" % (code, r[1]))
        return r


def cmd_verify(args):
    """Compare module flash to a hex file using CCP BUILD_CHKSUM in 1 KiB chunks.
    No unlock needed and nothing is written. Each chunk stalls the CDCM main loop
    for ~20 ms, so do this with the vehicle parked."""
    mem = load_hex(args.hexfile)
    can, bus = open_bus(args)
    bad = 0
    with bus:
        ccp = CCP(can, bus)
        ccp.cmd(0x01, [0x00, 0x00])                      # CONNECT station 0x0000
        v = ccp.cmd(0x1B, [0x02, 0x01])                  # GET_CCP_VERSION
        print("CCP version %d.%d" % (v[3], v[4]))
        try:
            for start in range(args.start, args.end, 0x400):
                ccp.cmd(0x02, [0x00, 0x00, 0x00, 0x00, start >> 8, start & 0xFF])     # SET_MTA
                r = ccp.cmd(0x0E, [0x00, 0x00, 0x04, 0x00], timeout=2.0)             # BUILD_CHKSUM 0x400
                img = bytes(mem.get(a, 0xFF) for a in range(start, start + 0x400))
                ok = r[4:8] == zlib.crc32(img).to_bytes(4, "big")
                bad += not ok
                print("0x%04X  module=%s file=%08X  %s" % (start, r[4:8].hex().upper(),
                                                          zlib.crc32(img), "ok" if ok else "DIFFERENT"))
        finally:
            ccp.cmd(0x07, [0x01, 0x00, 0x00, 0x00])      # DISCONNECT (end session)
    print("all chunks match" if not bad else "%d chunk(s) differ" % bad)
    return 1 if bad else 0


def cmd_ccp_key(args):
    seed = bytes.fromhex(args.seed)
    print(ccp_seed_to_key(seed).hex(" ").upper())


def cmd_patch_eeprom(args):
    """Write a copy of the hex with data-EEPROM byte 0x0A = 0x00 (for PICkit/IPE
    programming as a fallback if CAN is not available)."""
    out = []
    base = 0
    patched = False
    for line in open(args.hexfile):
        s = line.strip()
        if s.startswith(":") and int(s[7:9], 16) == 4:
            base = int(s[9:13], 16) << 16
        elif s.startswith(":") and int(s[7:9], 16) == 0:
            n, a = int(s[1:3], 16), int(s[3:7], 16)
            addr = base + a
            if addr <= 0xF00000 + EE_LATCH_ADDR < addr + n:
                data = bytearray.fromhex(s[9:9 + 2 * n])
                print("EEPROM[0x%02X]: 0x%02X -> 0x00" % (EE_LATCH_ADDR, data[0xF00000 + EE_LATCH_ADDR - addr]))
                data[0xF00000 + EE_LATCH_ADDR - addr] = 0x00
                rec = bytes([n, a >> 8, a & 0xFF, 0]) + bytes(data)
                s = ":" + rec.hex().upper() + "%02X" % ((-sum(rec)) & 0xFF)
                patched = True
        out.append(s)
    if not patched:
        sys.exit("EEPROM record for 0xF0000A not found in %s" % args.hexfile)
    open(args.out, "w").write("\n".join(out) + "\n")
    print("wrote %s" % args.out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--interface", default="socketcan", help="python-can interface (seeedstudio, pcan, socketcan, slcan...)")
    p.add_argument("--channel", default="can0")
    p.add_argument("--bitrate", type=int, default=500000)
    sp = p.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("monitor", help="decode CDCM frames")
    m.add_argument("--changes", action="store_true", help="only print when a frame's payload changes")
    m.set_defaults(fn=cmd_monitor)
    sp.add_parser("clear-latch", help="clear PTCHVMissing EEPROM latch via 0x776").set_defaults(fn=cmd_clear_latch)
    v = sp.add_parser("verify", help="compare module flash with a hex file via CCP BUILD_CHKSUM")
    v.add_argument("hexfile")
    v.add_argument("--start", type=lambda x: int(x, 0), default=0x0000)
    v.add_argument("--end", type=lambda x: int(x, 0), default=0x2800)
    v.set_defaults(fn=cmd_verify)
    k = sp.add_parser("ccp-key", help="compute CCP UNLOCK key from a 4-byte seed (hex)")
    k.add_argument("seed")
    k.set_defaults(fn=cmd_ccp_key)
    e = sp.add_parser("patch-eeprom", help="make a hex with EEPROM[0x0A]=0 for ICSP programming")
    e.add_argument("hexfile")
    e.add_argument("out")
    e.set_defaults(fn=cmd_patch_eeprom)
    args = p.parse_args()
    sys.exit(args.fn(args) or 0)


if __name__ == "__main__":
    main()
