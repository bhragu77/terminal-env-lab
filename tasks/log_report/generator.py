"""log_report generator: access log with query strings and malformed lines."""
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng, write_file  # noqa: E402

SALT = "log_report"
PATHS = ["/api/users", "/api/orders", "/api/items", "/health", "/login", "/static/app.js",
         "/api/search", "/api/cart", "/metrics", "/api/users/me"]
METHODS = ["GET", "GET", "GET", "POST", "PUT", "DELETE"]
STATUSES = [200] * 12 + [201, 204, 301, 304, 400, 401, 403, 404, 404, 500, 502, 503]

_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_METHOD = re.compile(r"^[A-Z]+$")
_STATUS = re.compile(r"^\d{3}$")
_LAT = re.compile(r"^(\d+)ms$")


def pct_for(seed):
    return [90, 95, 99][rng(SALT + ":pct", seed).randrange(3)]


def make_log(seed, n=None):
    r = rng(SALT, seed)
    n = n or r.randint(160, 260)
    weights = [r.randint(1, 9) for _ in PATHS]
    out = []
    for i in range(n):
        ts = "2026-03-%02dT%02d:%02d:%02dZ" % (r.randint(1, 28), r.randint(0, 23), r.randint(0, 59), r.randint(0, 59))
        path = r.choices(PATHS, weights=weights)[0]
        if r.random() < 0.2:
            path += "?%s=%d" % (r.choice(["q", "page", "id", "sort"]), r.randint(1, 99))
        line = "%s %s %s %d %dms" % (ts, r.choice(METHODS), path, r.choice(STATUSES),
                                     int(r.expovariate(1 / 120.0)) + 1)
        roll = r.random()
        if roll < 0.03:
            line = ""
        elif roll < 0.06:
            line = r.choice(["!!corrupted!!", "-- log rotated --", "\x00\x00junk", "GET /api/users"])
        elif roll < 0.08:
            parts = line.split()
            del parts[r.randrange(len(parts))]
            line = " ".join(parts)  # missing field
        elif roll < 0.10:
            line = line.replace("ms", "s")  # bad latency unit
        elif roll < 0.11:
            parts = line.split()
            parts[3] = "2x0"
            line = " ".join(parts)  # bad status
        elif roll < 0.12:
            line = line + " extra"
        out.append(line)
    return "\n".join(out) + "\n"


def parse_valid(text):
    rows = []
    for raw in text.splitlines():
        f = raw.split()
        if len(f) != 5:
            continue
        ts, method, path, status, lat = f
        m = _LAT.match(lat)
        if not (_TS.match(ts) and _METHOD.match(method) and path.startswith("/")
                and _STATUS.match(status) and m):
            continue
        rows.append((path.split("?", 1)[0], int(status), int(m.group(1))))
    return rows


def compute_report(text, pct):
    rows = parse_valid(text)
    n = len(rows)
    counts = {}
    for p, _s, _l in rows:
        counts[p] = counts.get(p, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    lats = sorted(l for _p, _s, l in rows)
    if n:
        rank = int(math.ceil(pct / 100.0 * n))
        pval = lats[max(rank, 1) - 1]
    else:
        pval = 0
    return {
        "total_requests": n,
        "error_rate": round(sum(1 for _p, s, _l in rows if 500 <= s <= 599) / float(n), 4) if n else 0.0,
        "top_endpoints": [{"path": p, "count": c} for p, c in top],
        "p%d_ms" % pct: pval,
    }


def generate(seed, workdir):
    write_file(workdir, "access.log", make_log(seed))
    return {"params": {"pct": pct_for(seed)}, "protected": []}
