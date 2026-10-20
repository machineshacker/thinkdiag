#!/usr/bin/env python3
"""
PCAN-View .trc reader + quick stats for CDCM-related traffic.

  python trc.py stats  <file.trc>...            ID histogram per file
  python trc.py dump   <file.trc> <id,id,...>   print frames for given IDs (hex)
  python trc.py uniq   <file.trc> <id,id,...>   print distinct payloads for given IDs
"""
import re
import sys
from collections import Counter, OrderedDict

LINE = re.compile(r"^\s*(\d+)\)\s+([\d.]+)\s+(\w+)\s+([0-9A-Fa-f]+)\s+(\d+)\s*((?:[0-9A-Fa-f]{2}\s*)*)")


def read(path):
    with open(path, encoding="latin-1") as fh:
        for l in fh:
            if l.startswith(";"):
                continue
            m = LINE.match(l)
            if not m:
                continue
            t = float(m.group(2))
            cid = int(m.group(4), 16)
            dlc = int(m.group(5))
            data = bytes.fromhex(m.group(6).replace(" ", ""))[:dlc]
            yield t, m.group(3), cid, data


def main():
    cmd = sys.argv[1]
    if cmd == "stats":
        for p in sys.argv[2:]:
            c = Counter()
            first = {}
            last = {}
            for t, typ, cid, data in read(p):
                c[cid] += 1
                first.setdefault(cid, t)
                last[cid] = t
            print("== %s" % p)
            for cid in sorted(c):
                n = c[cid]
                per = (last[cid] - first[cid]) / (n - 1) if n > 1 else 0
                print("  %03X  n=%-6d period~%.0fms" % (cid, n, per))
    elif cmd == "dump":
        ids = {int(x, 16) for x in sys.argv[3].split(",")}
        lim = int(sys.argv[4]) if len(sys.argv) > 4 else 10**9
        for t, typ, cid, data in read(sys.argv[2]):
            if cid in ids:
                print("%10.1f  %03X  %s" % (t, cid, data.hex(" ").upper()))
                lim -= 1
                if lim <= 0:
                    break
    elif cmd == "uniq":
        ids = {int(x, 16) for x in sys.argv[3].split(",")}
        seen = OrderedDict()
        for t, typ, cid, data in read(sys.argv[2]):
            if cid in ids:
                k = (cid, data)
                if k not in seen:
                    seen[k] = [t, 0]
                seen[k][1] += 1
        for (cid, data), (t, n) in seen.items():
            print("%10.1f  %03X  %-24s x%d" % (t, cid, data.hex(" ").upper(), n))


if __name__ == "__main__":
    main()
