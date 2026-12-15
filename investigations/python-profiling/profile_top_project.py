"""Report slowest project frames from a pstats file. Read-only."""
import os
import pstats
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(_HERE, "profile", "profile_all.pstats")
key = sys.argv[2] if len(sys.argv) > 2 else "cumtime"
n = int(sys.argv[3]) if len(sys.argv) > 3 else 35
idx = {"tottime": 0, "cumtime": 2}[key]

s = pstats.Stats(path)
rows = [(k, v) for k, v in s.stats.items() if "systems" in k[0].lower()]
rows.sort(key=lambda kv: -kv[1][idx])
for (f, l, fn), (cc, nc, tt, ct, cal) in rows[:n]:
    parts = f.replace("\\", "/").split("/")
    print("%8.2f %8.2f %9d  %s:%s %s" % (tt, ct, nc, "/".join(parts[-3:]), l, fn))
