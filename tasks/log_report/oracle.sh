# Reference solution: a reusable report.py with the percentile baked in.
cat > report.py <<PYEOF
#!/usr/bin/env python3
import json
import math
import re
import sys

PCT = ${ENVLAB_PCT}
TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
METHOD = re.compile(r"^[A-Z]+$")
STATUS = re.compile(r"^\d{3}$")
LAT = re.compile(r"^(\d+)ms$")


def main(src, dst):
    rows = []
    with open(src, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            f = raw.split()
            if len(f) != 5:
                continue
            ts, method, path, status, lat = f
            m = LAT.match(lat)
            if TS.match(ts) and METHOD.match(method) and path.startswith("/") and STATUS.match(status) and m:
                rows.append((path.split("?", 1)[0], int(status), int(m.group(1))))
    n = len(rows)
    counts = {}
    for p, _s, _l in rows:
        counts[p] = counts.get(p, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    lats = sorted(l for _p, _s, l in rows)
    pval = lats[max(int(math.ceil(PCT / 100.0 * n)), 1) - 1] if n else 0
    errors = sum(1 for _p, s, _l in rows if 500 <= s <= 599)
    out = {
        "total_requests": n,
        "error_rate": round(errors / float(n), 4) if n else 0.0,
        "top_endpoints": [{"path": p, "count": c} for p, c in top],
        "p%d_ms" % PCT: pval,
    }
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
PYEOF
python3 report.py access.log report.json
cat report.json
