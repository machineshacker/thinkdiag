#!/usr/bin/env python3
"""
PIC18 (standard instruction set, XINST=0) disassembler for the CDCM firmware dump.

Produces an annotated listing with:
  - recursive-descent code discovery from the reset/interrupt vectors
  - auto labels (sub_XXXX for call targets, loc_XXXX for branch targets)
  - SFR names (access bank and BSR=0xF / 0xE / 0xD banked ECAN registers)
  - user-supplied names/comments from a symbols file (analysis/symbols.txt)
  - cross references

Usage: python pic18dis.py <hexfile> <symbols.txt> <out.lst> [--json out.json]
"""
import re
import sys
import json
from collections import defaultdict

INC = (r"C:/Program Files/Microchip/MPLABX/v6.20/packs/Microchip/PIC18Fxxxx_DFP/"
       r"1.6.159/xc8/pic/include/proc/pic18f4580.inc")

# ----------------------------------------------------------------------------
# Device definitions
# ----------------------------------------------------------------------------

def load_sfrs(path):
    sfr = {}
    bits = defaultdict(dict)
    names = {}
    try:
        lines = open(path, encoding="latin-1").read().splitlines()
    except OSError:
        return sfr, bits
    for l in lines:
        m = re.match(r"^([A-Z][A-Z0-9]*)\s+equ\s+0([0-9A-F]{3})h", l)
        if m:
            name, addr = m.group(1), int(m.group(2), 16)
            if addr >= 0xD00 and addr not in sfr:
                sfr[addr] = name
                names[name] = addr
    for l in lines:
        m = re.match(r"^([A-Z][A-Z0-9]*)_([A-Z0-9_]+)_POSN\s+equ\s+0*([0-9A-F]+)h", l)
        if m and m.group(1) in names:
            reg, bit, pos = m.group(1), m.group(2), int(m.group(3), 16)
            a = names[reg]
            if sfr.get(a) != reg:
                continue
            cur = bits[a].get(pos)
            if cur is None or len(bit) < len(cur):
                bits[a][pos] = bit
    return sfr, bits


SFR, SFRBITS = load_sfrs(INC)

# Preferred names where the include file's first name is an obscure alias.
SFR_OVERRIDE = {
    0xF6F: "CANCON", 0xF6E: "CANSTAT",
    0xF60: "RXB0CON/WIN_CON", 0xF61: "RXB0SIDH/WIN_SIDH", 0xF62: "RXB0SIDL/WIN_SIDL",
    0xF63: "RXB0EIDH/WIN_EIDH", 0xF64: "RXB0EIDL/WIN_EIDL", 0xF65: "RXB0DLC/WIN_DLC",
    0xF66: "RXB0D0/WIN_D0", 0xF67: "RXB0D1/WIN_D1", 0xF68: "RXB0D2/WIN_D2",
    0xF69: "RXB0D3/WIN_D3", 0xF6A: "RXB0D4/WIN_D4", 0xF6B: "RXB0D5/WIN_D5",
    0xF6C: "RXB0D6/WIN_D6", 0xF6D: "RXB0D7/WIN_D7",
}
SFR.update(SFR_OVERRIDE)
BIT_OVERRIDE = {
    0xFF2: {0: "RBIF", 1: "INT0IF", 2: "TMR0IF", 3: "RBIE", 4: "INT0IE", 5: "TMR0IE", 6: "PEIE_GIEL", 7: "GIE_GIEH"},
    0xFD8: {0: "C", 1: "DC", 2: "Z", 3: "OV", 4: "N"},
    0xFA6: {0: "RD", 1: "WR", 2: "WREN", 3: "WRERR", 4: "FREE", 6: "CFGS", 7: "EEPGD"},
    0xF6F: {4: "ABAT", 5: "REQOP0", 6: "REQOP1", 7: "REQOP2"},
}
for a, d in BIT_OVERRIDE.items():
    SFRBITS[a].update(d)

MCP2515_CMDS = {
    0xC0: "MCP RESET", 0x03: "MCP READ / EE READ", 0x02: "MCP WRITE / EE WRITE",
    0x05: "MCP BIT MODIFY / EE RDSR", 0xA0: "MCP READ STATUS", 0xB0: "MCP RX STATUS",
    0x81: "MCP RTS TXB0", 0x82: "MCP RTS TXB1", 0x84: "MCP RTS TXB2",
    0x90: "MCP READ RXB0SIDH", 0x92: "MCP READ RXB0D0", 0x94: "MCP READ RXB1SIDH", 0x96: "MCP READ RXB1D0",
    0x40: "MCP LOAD TXB0SIDH", 0x41: "MCP LOAD TXB0D0", 0x42: "MCP LOAD TXB1SIDH",
    0x43: "MCP LOAD TXB1D0", 0x44: "MCP LOAD TXB2SIDH", 0x45: "MCP LOAD TXB2D0",
    0x06: "EE WREN", 0x04: "EE WRDI", 0x01: "EE WRSR",
}

# ----------------------------------------------------------------------------
# Hex loading
# ----------------------------------------------------------------------------

def load_hex(path):
    mem = {}
    base = 0
    for l in open(path):
        l = l.strip()
        if not l.startswith(":"):
            continue
        n = int(l[1:3], 16)
        a = int(l[3:7], 16)
        t = int(l[7:9], 16)
        b = bytes.fromhex(l[9:9 + 2 * n])
        if t == 4:
            base = int(l[9:13], 16) << 16
        elif t == 0:
            for i, x in enumerate(b):
                mem[base + a + i] = x
    return mem


# ----------------------------------------------------------------------------
# Symbols file
#   addr  name  [; comment]           code label (program address, hex)
#   ram   addr  name  [; comment]     RAM variable (hex)
#   cmt   addr  comment               inline comment at program address
#   data  start end  name [; comment]  mark range as data (not code)
#   entry addr                         extra code entry point (e.g. jump table target)
#   bit   addr bit name                name for a bit of an SFR / RAM byte (shown as comment)
# ----------------------------------------------------------------------------

class Symbols:
    def __init__(self):
        self.code = {}
        self.code_cmt = {}
        self.ram = {}
        self.ram_cmt = {}
        self.cmt = defaultdict(list)
        self.data = []
        self.entries = []
        self.bits = defaultdict(dict)

    @classmethod
    def load(cls, path):
        s = cls()
        try:
            lines = open(path, encoding="utf-8").read().splitlines()
        except OSError:
            return s
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            comment = ""
            if ";" in line:
                line, comment = line.split(";", 1)
                line, comment = line.strip(), comment.strip()
            parts = line.split()
            if parts[0] == "ram":
                a = int(parts[1], 16)
                s.ram[a] = parts[2]
                if comment:
                    s.ram_cmt[a] = comment
            elif parts[0] == "cmt":
                s.cmt[int(parts[1], 16)].append(" ".join(parts[2:]) + ((" " + comment) if comment else ""))
            elif parts[0] == "data":
                s.data.append((int(parts[1], 16), int(parts[2], 16), parts[3] if len(parts) > 3 else "data", comment))
            elif parts[0] == "bit":
                s.bits[int(parts[1], 16)][int(parts[2])] = parts[3]
            elif parts[0] == "entry":
                s.entries.append(int(parts[1], 16))
            else:
                a = int(parts[0], 16)
                s.code[a] = parts[1]
                if comment:
                    s.code_cmt[a] = comment
        return s


# ----------------------------------------------------------------------------
# Decoder
# ----------------------------------------------------------------------------

class Insn:
    __slots__ = ("addr", "size", "mn", "ops", "kind", "target", "f", "a", "d", "b", "k", "fs", "fd", "raw")

    def __init__(self, addr):
        self.addr = addr
        self.size = 2
        self.mn = "?"
        self.ops = []
        self.kind = "normal"   # normal, call, jump, cbranch, skip, ret, retfie
        self.target = None
        self.f = None
        self.a = None
        self.d = None
        self.b = None
        self.k = None
        self.fs = None
        self.fd = None
        self.raw = []


def word(mem, a):
    return mem.get(a, 0xFF) | (mem.get(a + 1, 0xFF) << 8)


def sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


BYTE_OPS_DA = {
    0x01: "decf", 0x04: "iorwf", 0x05: "andwf", 0x06: "xorwf", 0x07: "comf",
    0x08: "addwfc", 0x09: "addwf", 0x0A: "incf", 0x0B: "decfsz",
    0x0C: "rrcf", 0x0D: "rlcf", 0x0E: "swapf", 0x0F: "incfsz",
    0x10: "rrncf", 0x11: "rlncf", 0x12: "infsnz", 0x13: "dcfsnz",
    0x14: "movf", 0x15: "subfwb", 0x16: "subwfb", 0x17: "subwf",
}
SKIP_OPS = {"decfsz", "incfsz", "infsnz", "dcfsnz", "cpfslt", "cpfseq", "cpfsgt", "tstfsz", "btfss", "btfsc"}
BYTE_OPS_A = {0x0: "cpfslt", 0x1: "cpfseq", 0x2: "cpfsgt", 0x3: "tstfsz",
              0x4: "setf", 0x5: "clrf", 0x6: "negf", 0x7: "movwf"}
LIT_OPS = {0x8: "sublw", 0x9: "iorlw", 0xA: "xorlw", 0xB: "andlw",
           0xC: "retlw", 0xD: "mullw", 0xE: "movlw", 0xF: "addlw"}
CBR = {0: "bz", 1: "bnz", 2: "bc", 3: "bnc", 4: "bov", 5: "bnov", 6: "bn", 7: "bnn"}


def decode(mem, a):
    w = word(mem, a)
    i = Insn(a)
    i.raw = [w]
    hi4 = w >> 12
    if w == 0x0000:
        i.mn = "nop"
    elif w == 0x0003:
        i.mn = "sleep"
    elif w == 0x0004:
        i.mn = "clrwdt"
    elif w == 0x0005:
        i.mn = "push"
    elif w == 0x0006:
        i.mn = "pop"
    elif w == 0x0007:
        i.mn = "daw"
    elif 0x0008 <= w <= 0x000F:
        i.mn = ["tblrd*", "tblrd*+", "tblrd*-", "tblrd+*", "tblwt*", "tblwt*+", "tblwt*-", "tblwt+*"][w - 8]
    elif w in (0x0010, 0x0011):
        i.mn = "retfie"
        i.ops = ["FAST"] if w & 1 else []
        i.kind = "ret"
    elif w in (0x0012, 0x0013):
        i.mn = "return"
        i.ops = ["FAST"] if w & 1 else []
        i.kind = "ret"
    elif w == 0x00FF:
        i.mn = "reset"
        i.kind = "ret"
    elif (w & 0xFFF0) == 0x0100:
        i.mn = "movlb"
        i.k = w & 0xF
    elif (w & 0xFF00) >= 0x0800 and (w >> 8) <= 0x0F:
        i.mn = LIT_OPS[(w >> 8) & 0xF]
        i.k = w & 0xFF
        if i.mn == "retlw":
            i.kind = "ret"
    elif (w & 0xFC00) == 0x0000 and (w >> 9) == 1:
        i.mn = "mulwf"
        i.f = w & 0xFF
        i.a = (w >> 8) & 1
    elif hi4 <= 0x5 and (w >> 10) in BYTE_OPS_DA:
        i.mn = BYTE_OPS_DA[w >> 10]
        i.f = w & 0xFF
        i.a = (w >> 8) & 1
        i.d = (w >> 9) & 1
    elif hi4 == 0x6:
        i.mn = BYTE_OPS_A[(w >> 9) & 7]
        i.f = w & 0xFF
        i.a = (w >> 8) & 1
    elif hi4 in (0x7, 0x8, 0x9, 0xA, 0xB):
        i.mn = {0x7: "btg", 0x8: "bsf", 0x9: "bcf", 0xA: "btfss", 0xB: "btfsc"}[hi4]
        i.f = w & 0xFF
        i.a = (w >> 8) & 1
        i.b = (w >> 9) & 7
    elif hi4 == 0xC:
        w2 = word(mem, a + 2)
        i.raw.append(w2)
        i.size = 4
        i.mn = "movff"
        i.fs = w & 0xFFF
        i.fd = w2 & 0xFFF
        if (w2 >> 12) != 0xF:
            i.mn = "movff?"
    elif hi4 == 0xD:
        off = sext(w & 0x7FF, 11)
        i.target = a + 2 + 2 * off
        if w & 0x0800:
            i.mn = "rcall"
            i.kind = "call"
        else:
            i.mn = "bra"
            i.kind = "jump"
    elif (w & 0xF800) == 0xE000:
        i.mn = CBR[(w >> 8) & 7]
        i.target = a + 2 + 2 * sext(w & 0xFF, 8)
        i.kind = "cbranch"
    elif (w & 0xFE00) == 0xEC00:
        w2 = word(mem, a + 2)
        i.raw.append(w2)
        i.size = 4
        i.mn = "call"
        i.target = ((w & 0xFF) | ((w2 & 0xFFF) << 8)) * 2
        i.ops = ["FAST"] if w & 0x100 else []
        i.kind = "call"
    elif (w & 0xFFC0) == 0xEE00:
        w2 = word(mem, a + 2)
        i.raw.append(w2)
        i.size = 4
        i.mn = "lfsr"
        i.f = (w >> 4) & 3
        i.k = ((w & 0xF) << 8) | (w2 & 0xFF)
    elif (w & 0xFF00) == 0xEF00:
        w2 = word(mem, a + 2)
        i.raw.append(w2)
        i.size = 4
        i.mn = "goto"
        i.target = ((w & 0xFF) | ((w2 & 0xFFF) << 8)) * 2
        i.kind = "jump"
    elif hi4 == 0xF:
        i.mn = "nop2"
    else:
        i.mn = ".dw"
    if i.mn in SKIP_OPS:
        i.kind = "skip"
    return i


# ----------------------------------------------------------------------------
# Analysis
# ----------------------------------------------------------------------------

class Disasm:
    def __init__(self, mem, syms):
        self.mem = mem
        self.syms = syms
        self.insns = {}
        self.calls_to = defaultdict(set)    # target -> set(src)
        self.jumps_to = defaultdict(set)
        self.funcs = set()
        self.ram_refs = defaultdict(set)    # ram addr -> set(insn addr)
        self.datarange = []
        for s, e, n, c in syms.data:
            self.datarange.append((s, e))

    def in_data(self, a):
        return any(s <= a <= e for s, e in self.datarange)

    def explore(self, entries):
        work = list(entries)
        while work:
            a = work.pop()
            while True:
                if a in self.insns or a > 0x7FFF or self.in_data(a):
                    break
                if self.mem.get(a, 0xFF) == 0xFF and self.mem.get(a + 1, 0xFF) == 0xFF:
                    break
                ins = decode(self.mem, a)
                self.insns[a] = ins
                if ins.kind == "call":
                    self.calls_to[ins.target].add(a)
                    self.funcs.add(ins.target)
                    work.append(ins.target)
                elif ins.kind in ("jump", "cbranch"):
                    self.jumps_to[ins.target].add(a)
                    work.append(ins.target)
                if ins.kind in ("jump", "ret"):
                    break
                if ins.kind == "skip":
                    # the skipped instruction and the one after both reachable
                    nxt = a + 2
                    n2 = decode(self.mem, nxt)
                    work.append(nxt + n2.size)
                a += ins.size

    # ------------------------------------------------------------------
    # BSR dataflow. State per instruction = known BSR value or None
    # (conflict/unknown). Calls use a per-callee summary: "transparent"
    # if the callee never writes BSR, otherwise the common exit value.
    # ------------------------------------------------------------------
    def _succ(self, ins):
        a = ins.addr
        out = []
        if ins.kind == "ret":
            return out
        if ins.kind == "jump":
            return [ins.target]
        if ins.kind == "cbranch":
            return [ins.target, a + ins.size]
        if ins.kind == "skip":
            nxt = a + ins.size
            n2 = self.insns.get(nxt)
            out = [nxt]
            if n2 is not None:
                out.append(nxt + n2.size)
            return out
        return [a + ins.size]

    def bsr_flow(self):
        writes_bsr = {a for a, i in self.insns.items()
                      if (i.mn.startswith("movff") and i.fd == 0xFE0)
                      or (i.f == 0xE0 and i.a == 0 and i.mn in ("movwf", "clrf", "setf", "incf", "decf"))}
        entries = set(self.funcs) | {0x0004, 0x0008} | set(getattr(self, "unref", ()))
        body = {}
        for f in entries:
            seen = set()
            st = [f]
            while st:
                a = st.pop()
                if a in seen or a not in self.insns:
                    continue
                seen.add(a)
                ins = self.insns[a]
                for s in self._succ(ins):
                    if s in entries and s != f and ins.kind == "jump":
                        continue  # tail-jump into another function
                    st.append(s)
            body[f] = seen
        summary = {f: "transparent" for f in entries}
        entry_bsr = {f: None for f in entries}
        bsr_at = {}
        for _ in range(8):
            bsr_at = {}
            for f in entries:
                state = {}
                st = [(f, entry_bsr[f])]
                while st:
                    a, b = st.pop()
                    if a not in self.insns or a not in body[f]:
                        continue
                    if a in state:
                        nb = state[a] if state[a] == b else None
                        if nb == state[a]:
                            continue
                        b = nb
                    state[a] = b
                    ins = self.insns[a]
                    nb = b
                    if ins.mn == "movlb":
                        nb = ins.k
                    elif a in writes_bsr:
                        nb = None
                    elif ins.kind == "call":
                        sm = summary.get(ins.target, None)
                        nb = b if sm == "transparent" else sm
                    for s in self._succ(ins):
                        st.append((s, nb))
                for a, b in state.items():
                    if a in bsr_at and bsr_at[a] != b:
                        bsr_at[a] = None
                    else:
                        bsr_at.setdefault(a, b)
                calls_in = [a for a in body[f] if self.insns[a].kind == "call"]
                if not any(self.insns[a].mn == "movlb" or a in writes_bsr for a in body[f]) and all(
                        summary.get(self.insns[a].target) == "transparent" for a in calls_in):
                    summary[f] = "transparent"
                else:
                    vals = {state.get(a) for a in body[f] if self.insns[a].kind == "ret"}
                    summary[f] = vals.pop() if len(vals) == 1 else None
            # entry BSR of each function = agreement of all call sites
            for f in entries:
                srcs = self.calls_to.get(f, set()) | {j for j in self.jumps_to.get(f, set())
                                                      if self.insns[j].kind == "jump"}
                vals = {bsr_at.get(c) for c in srcs}
                entry_bsr[f] = vals.pop() if len(vals) == 1 else None
        self.bsr_at = bsr_at
        self.bsr_summary = summary

    # effective data address for a file-register operand
    def faddr(self, ins, bsr):
        f = ins.f
        if ins.a == 0:
            return f if f < 0x60 else 0xF00 | f
        if bsr is None:
            return None
        return (bsr << 8) | f

    def name_ram(self, addr):
        if addr is None:
            return None
        if addr in self.syms.ram:
            return self.syms.ram[addr]
        if addr in SFR:
            return SFR[addr]
        return None

    def fmt_f(self, ins, bsr):
        ea = self.faddr(ins, bsr)
        nm = self.name_ram(ea)
        if nm:
            s = nm
        elif ea is not None:
            s = "0x%03X" % ea
        else:
            s = "0x%02X" % ins.f
        if ins.a == 1 and ea is None:
            s += ", BANKED"
        return s, ea

    def label(self, a):
        if a in self.syms.code:
            return self.syms.code[a]
        if a in self.funcs:
            return "sub_%04X" % a
        if a in getattr(self, "unref", ()):
            return "unref_%04X" % a
        if a in self.jumps_to:
            return "loc_%04X" % a
        return "0x%04X" % a

    def run(self):
        entries = [0x0000, 0x0008, 0x0018] + self.syms.entries + list(self.syms.code.keys())
        self.explore([e for e in entries if e < 0x8000])
        # Sweep gaps: code not reached from the vectors (dead library code or
        # computed-jump targets). Each gap start becomes an "unref_" entry.
        self.unref = set()
        while True:
            gaps = []
            prev_end = None
            for a in sorted(self.insns):
                ins = self.insns[a]
                if prev_end is not None and a > prev_end and ins is not None:
                    pass
                prev_end = a + ins.size
            code_addrs = sorted(a for a in self.mem if a < 0x8000 and self.mem[a] != 0xFF)
            covered = set()
            for a, ins in self.insns.items():
                covered.update(range(a, a + ins.size))
            for a in code_addrs:
                if a % 2 == 0 and a not in covered and (a - 2) in covered and not self.in_data(a):
                    gaps.append(a)
            gaps = [g for g in gaps if g not in self.unref]
            if not gaps:
                break
            for g in gaps:
                self.unref.add(g)
            self.explore(gaps)
        for a in self.syms.code:
            if a < 0x8000:
                self.funcs.add(a) if a in self.calls_to or self.syms.code[a].startswith(("f_", "isr", "sub_")) else None

    def listing(self):
        self.bsr_flow()
        out = []
        mem = self.mem
        addrs = sorted(a for a in mem if a < 0x8000)
        if not addrs:
            return ""
        a = 0
        end = max(addrs) + 1
        bsr = None
        last_lit = None
        prev_fallthrough = False
        while a < end:
            if a in self.insns:
                ins = self.insns[a]
                is_target = (a in self.jumps_to or a in self.calls_to or a in self.syms.code
                             or a in getattr(self, "unref", ()))
                if a in getattr(self, "unref", ()) and a not in self.funcs:
                    out.append("")
                    out.append("; ---- unreferenced code (no static caller found) ----")
                if is_target:
                    bsr = None if a in self.calls_to or a in self.jumps_to else bsr
                if a in self.funcs or (a in self.syms.code):
                    out.append("")
                    out.append(";" + "=" * 78)
                    callers = sorted(self.calls_to.get(a, []))
                    out.append("; %s   @0x%04X" % (self.label(a), a))
                    if a in self.syms.code_cmt:
                        out.append("; " + self.syms.code_cmt[a])
                    if callers:
                        cl = ", ".join("%s+%X" % self._owner(c) for c in callers[:12])
                        out.append("; called from: " + cl + (" ..." if len(callers) > 12 else ""))
                    out.append(";" + "=" * 78)
                if is_target:
                    jl = sorted(self.jumps_to.get(a, []))
                    out.append("%s:%s" % (self.label(a), ("    ; <- " + ", ".join("%04X" % j for j in jl[:8])) if jl else ""))
                for c in self.syms.cmt.get(a, []):
                    out.append("                                ; " + c)
                bsr = self.bsr_at.get(a)
                text, cmt, _, last_lit = self.render(ins, bsr, last_lit)
                rawhex = " ".join("%04X" % r for r in ins.raw)
                line = "  %04X  %-10s  %-8s %s" % (a, rawhex, ins.mn, text)
                if cmt:
                    line = "%-64s ; %s" % (line, cmt)
                out.append(line)
                if ins.kind in ("jump", "ret"):
                    out.append("")
                a += ins.size
            else:
                # data / unreachable
                s = a
                buf = []
                while a < end and a not in self.insns and len(buf) < 16:
                    buf.append(mem.get(a, 0xFF))
                    a += 1
                if all(b == 0xFF for b in buf):
                    continue
                asc = "".join(chr(b) if 32 <= b < 127 else "." for b in buf)
                tag = ""
                for ds, de, dn, dc in self.syms.data:
                    if ds <= s <= de:
                        tag = "  ; " + dn + ((" - " + dc) if dc else "")
                out.append("  %04X  .db %-48s |%s|%s" % (s, " ".join("%02X" % b for b in buf), asc, tag))
        return "\n".join(out)

    def _owner(self, a):
        best = None
        for f in set(self.funcs) | set(a for a in self.syms.code if a < 0x8000):
            if f <= a and (best is None or f > best):
                best = f
        if best is None:
            return ("0x0000", a)
        return (self.label(best), a - best)

    def render(self, ins, bsr, last_lit):
        cmt = ""
        mn = ins.mn
        text = ""
        if mn == "movlb":
            text = "0x%X" % ins.k
            bsr = ins.k
        elif mn in LIT_OPS.values():
            text = "0x%02X" % ins.k
            if mn == "movlw":
                last_lit = ins.k
                if 32 <= ins.k < 127:
                    cmt = "%d '%s'" % (ins.k, chr(ins.k))
                else:
                    cmt = "%d" % ins.k
        elif ins.f is not None and mn != "lfsr":
            fs, ea = self.fmt_f(ins, bsr)
            if ea is not None:
                self.ram_refs[ea].add(ins.addr)
            if ins.b is not None:
                bn = None
                if ea is not None:
                    bn = self.syms.bits.get(ea, {}).get(ins.b) or SFRBITS.get(ea, {}).get(ins.b)
                text = "%s, %d" % (fs, ins.b)
                if bn:
                    cmt = bn
            elif ins.d is not None:
                text = "%s, %s" % (fs, "F" if ins.d else "W")
            else:
                text = fs
            if mn == "movwf" and ea == 0xFC9 and last_lit is not None:
                cmt = "SPI <- 0x%02X %s" % (last_lit, MCP2515_CMDS.get(last_lit, ""))
            if ea is not None and ea in self.syms.ram_cmt and not cmt:
                cmt = self.syms.ram_cmt[ea]
        elif mn == "lfsr":
            nm = self.name_ram(ins.k)
            text = "FSR%d, 0x%03X" % (ins.f, ins.k) + (" (%s)" % nm if nm else "")
            self.ram_refs[ins.k].add(ins.addr)
        elif mn.startswith("movff"):
            ns = self.name_ram(ins.fs) or "0x%03X" % ins.fs
            nd = self.name_ram(ins.fd) or "0x%03X" % ins.fd
            text = "%s, %s" % (ns, nd)
            self.ram_refs[ins.fs].add(ins.addr)
            self.ram_refs[ins.fd].add(ins.addr)
        elif ins.target is not None:
            text = self.label(ins.target)
            if ins.ops:
                text += ", " + ",".join(ins.ops)
        elif ins.ops:
            text = ",".join(ins.ops)
        if mn not in ("movlw",) and ins.kind != "skip":
            pass
        if ins.kind in ("call",):
            last_lit = last_lit
        if self.syms.cmt.get(ins.addr) is None and ins.addr in self.syms.code_cmt and not cmt:
            pass
        return text, cmt, bsr, (last_lit if mn in ("movlw",) or (mn == "movwf") else last_lit)


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    mem = load_hex(sys.argv[1])
    syms = Symbols.load(sys.argv[2])
    d = Disasm(mem, syms)
    d.run()
    lst = d.listing()
    open(sys.argv[3], "w", encoding="utf-8").write(lst + "\n")
    if "--json" in sys.argv:
        jpath = sys.argv[sys.argv.index("--json") + 1]
        info = {
            "functions": {("%04X" % f): {"name": d.label(f), "callers": ["%04X" % c for c in sorted(d.calls_to.get(f, []))]}
                          for f in sorted(d.funcs)},
            "ram_refs": {("%03X" % r): ["%04X" % x for x in sorted(v)] for r, v in sorted(d.ram_refs.items())},
        }
        json.dump(info, open(jpath, "w"), indent=1)
    print("insns=%d funcs=%d" % (len(d.insns), len(d.funcs)))


if __name__ == "__main__":
    main()
