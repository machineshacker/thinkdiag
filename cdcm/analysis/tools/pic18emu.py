#!/usr/bin/env python3
"""
Minimal PIC18 instruction emulator used to verify ported routines (seed/key,
CRC, table interpolation) against the original firmware.

It reuses the decoder from pic18dis.py. Only the core data/ALU/branch/table
instructions are implemented; peripherals are plain RAM. Call a routine with
Emu.call(addr) - it runs until the matching return.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pic18dis import decode, load_hex  # noqa: E402

STATUS, WREG, BSR = 0xFD8, 0xFE8, 0xFE0
FSR = {0: (0xFE9, 0xFEA), 1: (0xFE1, 0xFE2), 2: (0xFD9, 0xFDA)}
INDF = {0xFEF: (0, 0), 0xFEE: (0, 1), 0xFED: (0, -1), 0xFEC: (0, 2),
        0xFE7: (1, 0), 0xFE6: (1, 1), 0xFE5: (1, -1), 0xFE4: (1, 2),
        0xFDF: (2, 0), 0xFDE: (2, 1), 0xFDD: (2, -1), 0xFDC: (2, 2)}
TBLPTR = (0xFF6, 0xFF7, 0xFF8)
TABLAT = 0xFF5
PROD = (0xFF3, 0xFF4)
C, DC, Z, OV, N = 0, 1, 2, 3, 4


class Emu:
    def __init__(self, mem):
        self.mem = mem
        self.ram = bytearray(0x1000)
        self.pc = 0
        self.stack = []
        self.cycles = 0
        self.hooks = {}   # addr -> callable(emu) executed instead of insn

    # --- register helpers ---------------------------------------------------
    @property
    def w(self):
        return self.ram[WREG]

    @w.setter
    def w(self, v):
        self.ram[WREG] = v & 0xFF

    def flag(self, b):
        return (self.ram[STATUS] >> b) & 1

    def setflag(self, b, v):
        if v:
            self.ram[STATUS] |= 1 << b
        else:
            self.ram[STATUS] &= ~(1 << b) & 0xFF

    def fsr(self, n):
        lo, hi = FSR[n]
        return ((self.ram[hi] & 0x0F) << 8) | self.ram[lo]

    def set_fsr(self, n, v):
        lo, hi = FSR[n]
        self.ram[lo] = v & 0xFF
        self.ram[hi] = (v >> 8) & 0x0F

    def resolve(self, addr):
        """Indirect registers -> target address (with post/pre effects)."""
        if addr in INDF:
            n, mode = INDF[addr]
            a = self.fsr(n)
            if mode == 2:                     # PLUSW
                a = (a + (self.w if self.w < 128 else self.w - 256)) & 0xFFF
            elif mode == 1:
                self.set_fsr(n, a + 1)
            elif mode == -1:
                self.set_fsr(n, a - 1)
            return a
        return addr

    def rd(self, addr):
        return self.ram[self.resolve(addr)]

    def wr(self, addr, v):
        self.ram[self.resolve(addr)] = v & 0xFF

    def ea(self, ins):
        if ins.a == 0:
            return ins.f if ins.f < 0x60 else 0xF00 | ins.f
        return ((self.ram[BSR] & 0xF) << 8) | ins.f

    def nz(self, v):
        self.setflag(Z, (v & 0xFF) == 0)
        self.setflag(N, v & 0x80)

    def add(self, a, b, cin=0):
        r = a + b + cin
        self.setflag(C, r > 0xFF)
        self.setflag(DC, ((a & 0xF) + (b & 0xF) + cin) > 0xF)
        self.setflag(OV, (~(a ^ b) & (a ^ r)) & 0x80)
        self.nz(r)
        return r & 0xFF

    def sub(self, a, b, bin_=0):   # a - b - borrow
        r = a - b - bin_
        self.setflag(C, r >= 0)
        self.setflag(DC, ((a & 0xF) - (b & 0xF) - bin_) >= 0)
        self.setflag(OV, ((a ^ b) & (a ^ r)) & 0x80)
        self.nz(r)
        return r & 0xFF

    def tblptr(self):
        return self.ram[TBLPTR[0]] | (self.ram[TBLPTR[1]] << 8) | (self.ram[TBLPTR[2]] << 16)

    def set_tblptr(self, v):
        self.ram[TBLPTR[0]] = v & 0xFF
        self.ram[TBLPTR[1]] = (v >> 8) & 0xFF
        self.ram[TBLPTR[2]] = (v >> 16) & 0x3F

    # --- execution ----------------------------------------------------------
    def step(self):
        if self.pc in self.hooks:
            self.hooks[self.pc](self)
            return
        ins = decode(self.mem, self.pc)
        nxt = self.pc + ins.size
        mn = ins.mn
        self.cycles += 1

        def dest(v):
            if ins.d:
                self.wr(self.ea(ins), v)
            else:
                self.w = v

        if mn in ("nop", "nop2", "clrwdt"):
            pass
        elif mn == "movlw":
            self.w = ins.k
        elif mn == "movlb":
            self.ram[BSR] = ins.k
        elif mn == "addlw":
            self.w = self.add(self.w, ins.k)
        elif mn == "sublw":
            self.w = self.sub(ins.k, self.w)
        elif mn == "andlw":
            self.w = self.w & ins.k
            self.nz(self.w)
        elif mn == "iorlw":
            self.w = self.w | ins.k
            self.nz(self.w)
        elif mn == "xorlw":
            self.w = self.w ^ ins.k
            self.nz(self.w)
        elif mn == "mullw":
            p = self.w * ins.k
            self.ram[PROD[0]], self.ram[PROD[1]] = p & 0xFF, p >> 8
        elif mn == "retlw":
            self.w = ins.k
            nxt = self.stack.pop()
        elif mn == "return":
            nxt = self.stack.pop()
        elif mn == "movwf":
            self.wr(self.ea(ins), self.w)
        elif mn == "clrf":
            self.wr(self.ea(ins), 0)
            self.setflag(Z, 1)
        elif mn == "setf":
            self.wr(self.ea(ins), 0xFF)
        elif mn == "negf":
            a = self.ea(ins)
            self.wr(a, self.sub(0, self.rd(a)))
        elif mn == "mulwf":
            p = self.w * self.rd(self.ea(ins))
            self.ram[PROD[0]], self.ram[PROD[1]] = p & 0xFF, p >> 8
        elif mn == "movf":
            v = self.rd(self.ea(ins))
            self.nz(v)
            dest(v)
        elif mn in ("addwf", "addwfc"):
            v = self.add(self.rd(self.ea(ins)), self.w, self.flag(C) if mn == "addwfc" else 0)
            dest(v)
        elif mn in ("subwf", "subwfb"):
            v = self.sub(self.rd(self.ea(ins)), self.w, (1 - self.flag(C)) if mn == "subwfb" else 0)
            dest(v)
        elif mn == "subfwb":
            v = self.sub(self.w, self.rd(self.ea(ins)), 1 - self.flag(C))
            dest(v)
        elif mn in ("andwf", "iorwf", "xorwf"):
            f = self.rd(self.ea(ins))
            v = {"andwf": f & self.w, "iorwf": f | self.w, "xorwf": f ^ self.w}[mn]
            self.nz(v)
            dest(v)
        elif mn == "comf":
            v = ~self.rd(self.ea(ins)) & 0xFF
            self.nz(v)
            dest(v)
        elif mn in ("incf", "decf"):
            f = self.rd(self.ea(ins))
            v = self.add(f, 1) if mn == "incf" else self.sub(f, 1)
            dest(v)
        elif mn in ("incfsz", "infsnz", "decfsz", "dcfsnz"):
            f = self.rd(self.ea(ins))
            v = (f + 1) & 0xFF if mn in ("incfsz", "infsnz") else (f - 1) & 0xFF
            dest(v)
            skip = (v == 0) if mn in ("incfsz", "decfsz") else (v != 0)
            if skip:
                nxt += decode(self.mem, nxt).size
        elif mn in ("rrcf", "rlcf", "rrncf", "rlncf"):
            f = self.rd(self.ea(ins))
            if mn == "rrcf":
                v = (f >> 1) | (self.flag(C) << 7)
                self.setflag(C, f & 1)
            elif mn == "rlcf":
                v = ((f << 1) | self.flag(C)) & 0xFF
                self.setflag(C, f & 0x80)
            elif mn == "rrncf":
                v = (f >> 1) | ((f & 1) << 7)
            else:
                v = ((f << 1) | (f >> 7)) & 0xFF
            self.nz(v)
            dest(v)
        elif mn == "swapf":
            f = self.rd(self.ea(ins))
            dest(((f << 4) | (f >> 4)) & 0xFF)
        elif mn in ("cpfseq", "cpfsgt", "cpfslt", "tstfsz"):
            f = self.rd(self.ea(ins))
            skip = {"cpfseq": f == self.w, "cpfsgt": f > self.w,
                    "cpfslt": f < self.w, "tstfsz": f == 0}[mn]
            if skip:
                nxt += decode(self.mem, nxt).size
        elif mn in ("bsf", "bcf", "btg"):
            a = self.ea(ins)
            f = self.rd(a)
            m = 1 << ins.b
            self.wr(a, f | m if mn == "bsf" else (f & ~m if mn == "bcf" else f ^ m))
        elif mn in ("btfss", "btfsc"):
            f = self.rd(self.ea(ins))
            bit = (f >> ins.b) & 1
            if (mn == "btfss" and bit) or (mn == "btfsc" and not bit):
                nxt += decode(self.mem, nxt).size
        elif mn == "movff":
            self.wr(ins.fd, self.rd(ins.fs))
        elif mn == "lfsr":
            self.set_fsr(ins.f, ins.k)
        elif mn in ("bra", "goto"):
            nxt = ins.target
        elif mn in ("rcall", "call"):
            self.stack.append(nxt)
            nxt = ins.target
        elif mn in ("bz", "bnz", "bc", "bnc", "bov", "bnov", "bn", "bnn"):
            cond = {"bz": self.flag(Z), "bnz": not self.flag(Z), "bc": self.flag(C),
                    "bnc": not self.flag(C), "bov": self.flag(OV), "bnov": not self.flag(OV),
                    "bn": self.flag(N), "bnn": not self.flag(N)}[mn]
            if cond:
                nxt = ins.target
        elif mn.startswith("tblrd"):
            p = self.tblptr()
            if mn == "tblrd+*":
                p += 1
            self.ram[TABLAT] = self.mem.get(p, 0xFF)
            if mn == "tblrd*+":
                p += 1
            elif mn == "tblrd*-":
                p -= 1
            self.set_tblptr(p)
        else:
            raise NotImplementedError("%04X %s" % (self.pc, mn))
        self.pc = nxt

    def call(self, addr, max_steps=2_000_000):
        self.stack = [0xDEAD]
        self.pc = addr
        n = 0
        while self.pc != 0xDEAD:
            self.step()
            n += 1
            if n > max_steps:
                raise RuntimeError("runaway at %04X" % self.pc)


if __name__ == "__main__":
    import zlib
    here = os.path.dirname(os.path.abspath(__file__))
    mem = load_hex(os.path.join(here, "..", "..", "cdcm.hex"))
    sys.path.insert(0, here)
    from cdcm_tool import ccp_seed_to_key

    e = Emu(mem)
    import random
    rnd = random.Random(1)
    # seed/key routine @0x0FB2: in-place on 4 bytes at [0x020]
    for _ in range(200):
        seed = bytes(rnd.randrange(256) for _ in range(4))
        e.ram[0xA5:0xA9] = seed
        e.ram[0x20] = 0xA5
        e.call(0x0FB2)
        assert bytes(e.ram[0xA5:0xA9]) == ccp_seed_to_key(seed), seed.hex()
    print("seed->key port matches firmware (200 random seeds)")

    # CRC routine @0x0F12 over flash 0x0000..len -> RAM 0x100+[0x024]
    for start, length in ((0x0000, 0x2810), (0x0000, 0x8000), (0x1000, 0x40)):
        e.ram[0x20], e.ram[0x21] = start & 0xFF, start >> 8
        e.ram[0x22], e.ram[0x23] = length & 0xFF, length >> 8
        e.ram[0x24] = 0x71
        e.call(0x0F12, max_steps=50_000_000)
        fw = bytes(e.ram[0x171:0x175])
        img = bytes(mem.get(a, 0xFF) for a in range(start, start + length))
        assert fw == zlib.crc32(img).to_bytes(4, "big"), (fw.hex(), hex(zlib.crc32(img)))
        print("crc32 0x%04X+0x%04X = %s (matches zlib.crc32)" % (start, length, fw.hex().upper()))

    # evaporator NTC table @0x12C4
    for adc in (0, 64, 300, 512, 800, 1023):
        e.ram[0x1F], e.ram[0x20], e.ram[0x21] = adc & 0xFF, adc >> 8, 0
        e.call(0x12C4)
        v = e.ram[0x22] | (e.ram[0x23] << 8)
        v = v - 0x10000 if v & 0x8000 else v
        print("evap NTC adc=%4d -> %6.1f degC" % (adc, v / 10))
