import pstats, os, sys

_HERE = os.path.dirname(os.path.abspath(__file__))
path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(_HERE, "profile", "profile_all.pstats")
key = sys.argv[2] if len(sys.argv) > 2 else "tottime"
n = int(sys.argv[3]) if len(sys.argv) > 3 else 30

s = pstats.Stats(path)
rows = sorted(s.stats.items(), key=lambda kv: -kv[1][0 if key == "tottime" else 2])
rows = sorted(s.stats.items(), key=lambda kv: -(kv[1][0] if key == "tottime" else kv[1][2]))
for (f, l, fn), (cc, nc, tt, ct, cal) in rows[:n]:
    short = os.path.basename(f.replace("\\", "/")) if "\\" in f or "/" in f else f
    where = ""
    if "\\" in f or "/" in f:
        parts = f.replace("\\", "/").split("/")
        where = "/".join(parts[-3:])
    else:
        where = f
    print("%8.2f %10d %8.2f  %s:%s  %s" % (tt, nc, ct, where, l, fn))
