"""sql_query verifier. Reference rows come from a reference SQL run in THIS
process on regenerated DBs; the agent's SQL runs in a subprocess on a
read-only connection with PRAGMA query_only and a progress-handler timeout."""
import os
import re
import shutil

from envlab.taskkit import hidden_seed, overlap_score

SNIPPET = r'''
import sqlite3, time
job = payload()
out = {}
for label, db in job["dbs"]:
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
        con.execute("PRAGMA query_only = 1")
        deadline = time.monotonic() + 5.0
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
        cur = con.execute(job["sql"])
        cols = [d[0] for d in (cur.description or [])]
        rows = [list(r) for r in cur.fetchmany(5000)]
        out[label] = {"ok": True, "cols": cols, "rows": rows}
        con.close()
    except Exception as e:
        out[label] = {"ok": False, "err": repr(e)[:300]}
RESULT = out
'''

_COMMENT = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def is_single_select(sql):
    s = _COMMENT.sub(" ", sql).strip()
    s = s.rstrip().rstrip(";").strip()
    if not s or ";" in s:
        return False
    return re.match(r"^(select|with)\b", s, re.I) is not None


def normalise(rows):
    out = []
    for r in rows:
        try:
            out.append((str(r[0]), int(r[1]), round(float(r[2]), 2)))
        except (TypeError, ValueError, IndexError):
            out.append(("<bad row>", repr(r)))
    return out


def verify(ctx):
    names = ["read_only_select", "columns", "visible_set", "hidden_set", "hidden_order"]
    sql = ctx.read_text("query.sql")
    if not sql or not sql.strip():
        return {"checks": {n: 0.0 for n in names}, "detail": "query.sql missing or empty"}
    if not is_single_select(sql):
        return {"checks": {n: 0.0 for n in names}, "detail": "not a single read-only SELECT"}

    year, min_orders = ctx.params["year"], ctx.params["min_orders"]
    tmp = ctx.temp_dir()
    vis_db, hid_db = os.path.join(tmp, "visible.db"), os.path.join(tmp, "hidden.db")
    ctx.gen.build_db(vis_db, ctx.seed)
    ctx.gen.build_db(hid_db, hidden_seed(ctx.seed), year=year)
    exp_vis = normalise(ctx.gen.reference_rows(vis_db, year, min_orders))
    exp_hid = normalise(ctx.gen.reference_rows(hid_db, year, min_orders))

    files = {}
    for name, p in [("_v.db", vis_db), ("_h.db", hid_db)]:
        with open(p, "rb") as fh:
            files[name] = fh.read()
    res = ctx.run_py(SNIPPET, payload={"sql": sql, "dbs": [["visible", "_v.db"], ["hidden", "_h.db"]]},
                     timeout=20, files=files)
    shutil.rmtree(tmp, ignore_errors=True)
    checks = {"read_only_select": 1.0, "columns": 0.0, "visible_set": 0.0, "hidden_set": 0.0,
              "hidden_order": 0.0}
    if not res.ok:
        return {"checks": checks, "detail": "query runner failed: %s" % res.error}
    v, h = res.value.get("visible", {}), res.value.get("hidden", {})
    details = []
    for label, r in [("visible", v), ("hidden", h)]:
        if not r.get("ok"):
            details.append("%s: %s" % (label, r.get("err")))
    if v.get("ok"):
        checks["columns"] = 1.0 if [c.lower() for c in v["cols"]] == ["name", "orders", "total"] else 0.0
        got = normalise(v["rows"])
        checks["visible_set"] = overlap_score(exp_vis, got)
    if h.get("ok"):
        got_h = normalise(h["rows"])
        checks["hidden_set"] = overlap_score(exp_hid, got_h)
        checks["hidden_order"] = 1.0 if got_h == exp_hid else 0.0
        if got_h != exp_hid:
            details.append("hidden: expected %d rows (first %s) got %d rows (first %s)" % (
                len(exp_hid), exp_hid[:2], len(got_h), got_h[:2]))
    return {"checks": checks, "detail": "; ".join(details) or "ok"}
