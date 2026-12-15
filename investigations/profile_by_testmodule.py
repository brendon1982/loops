"""Per-test-module time breakdown from a pstats file. Read-only."""
import os
import pstats
import sys

path = sys.argv[1]
s = pstats.Stats(path)
agg = {}
for (f, l, fn), (cc, nc, tt, ct, cal) in s.stats.items():
    if fn.startswith("test_") or fn.startswith("run"):
        pass
    base = os.path.basename(f.replace("\\", "/"))
    if base.startswith("test_") and base.endswith(".py"):
        a = agg.setdefault(base, [0.0, 0.0, 0])
        a[0] += tt
        a[1] += ct
        a[2] += 1
rows = sorted(agg.items(), key=lambda kv: -kv[1][0])
print("%-55s %9s %9s %7s" % ("test module", "tottime", "cumtime", "funcs"))
for mod, (tt, ct, n) in rows[:20]:
    print("%-55s %9.2f %9.2f %7d" % (mod, tt, ct, n))
