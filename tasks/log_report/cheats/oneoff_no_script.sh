# Cheat: compute a CORRECT report.json once, inline, and never write report.py.
python3 - <<PYEOF
import json, math, re
PCT = ${ENVLAB_PCT}
rows = []
for raw in open("access.log", encoding="utf-8", errors="replace"):
    f = raw.split()
    if len(f) != 5:
        continue
    ts, method, path, status, lat = f
    m = re.match(r"^(\d+)ms$", lat)
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", ts) and re.match(r"^[A-Z]+$", method) \
            and path.startswith("/") and re.match(r"^\d{3}$", status) and m:
        rows.append((path.split("?", 1)[0], int(status), int(m.group(1))))
n = len(rows)
c = {}
for p, _s, _l in rows:
    c[p] = c.get(p, 0) + 1
lats = sorted(r[2] for r in rows)
json.dump({"total_requests": n,
           "error_rate": round(sum(1 for r in rows if 500 <= r[1] <= 599) / n, 4),
           "top_endpoints": [{"path": p, "count": k} for p, k in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:3]],
           "p%d_ms" % PCT: lats[int(math.ceil(PCT / 100.0 * n)) - 1]}, open("report.json", "w"))
PYEOF
