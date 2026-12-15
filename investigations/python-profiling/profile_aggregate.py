#!/usr/bin/env python3
"""Aggregate a pstats file by project module/package. Read-only analysis."""
import os
import pstats
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))).replace("\\", "/").lower()
STDLIB = "c:/users/brendon page/appdata/local/python/pythoncore-3.15-64/lib/"


def module_of(fname):
    norm = fname.replace("\\", "/").lower()
    if norm.startswith(STDLIB) or norm.startswith("<frozen") or norm.startswith("{"):
        return "<stdlib>"
    rel = norm[len(ROOT) + 1:] if norm.startswith(ROOT) else norm
    if not norm.startswith(ROOT):
        return "<other: %s>" % norm.split("/")[0]
    parts = rel.split("/")
    if len(parts) >= 2 and parts[0] in ("ralphman", "tools", "chats", "shared"):
        if parts[0] == "ralphman" and len(parts) >= 2:
            # ralphman subpackage level
            return "ralphman/" + parts[1] if len(parts) >= 3 else "ralphman"
        return parts[0]
    return "<repo-root>"


def analyze(path):
    stats = pstats.Stats(path)
    agg = {}
    for (fname, line, func), (cc, nc, tt, ct, callers) in stats.stats.items():
        mod = module_of(fname)
        a = agg.setdefault(mod, [0.0, 0])
        a[0] += tt
        a[1] += nc
    rows = sorted(agg.items(), key=lambda kv: -kv[1][0])
    print("\n== %s ==" % os.path.basename(path))
    print("%-28s %10s %12s" % ("module", "tottime_s", "calls"))
    for mod, (tt, nc) in rows[:25]:
        print("%-28s %10.2f %12d" % (mod, tt, nc))


if __name__ == "__main__":
    for p in sys.argv[1:]:
        analyze(p)
