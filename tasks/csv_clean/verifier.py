"""csv_clean verifier: compares parsed rows (line-ending agnostic) against the
reference cleaner run on REGENERATED inputs; also runs clean.py on a hidden CSV."""
import csv
import io

from envlab.taskkit import hidden_seed, overlap_score

HEADER = ["id", "date", "amount", "category"]


def parse(text):
    if text is None:
        return None
    try:
        return [r for r in csv.reader(io.StringIO(text)) if r]
    except csv.Error:
        return None


def score(expected_rows, produced_text):
    got = parse(produced_text)
    if not got:
        return 0.0, 0.0, "no parseable output"
    data = got[1:] if got[0] == HEADER else got
    rows_s = overlap_score([tuple(r) for r in expected_rows], [tuple(r) for r in data])
    exact = 1.0 if got == [HEADER] + [list(r) for r in expected_rows] else 0.0
    detail = ""
    if exact < 1.0:
        missing = [r for r in expected_rows if list(r) not in data][:2]
        extra = [r for r in data if r not in [list(x) for x in expected_rows]][:2]
        detail = "header_ok=%s missing=%s extra=%s" % (got[0] == HEADER, missing, extra)
    return rows_s, exact, detail


def verify(ctx):
    gen = ctx.gen
    details = []
    exp_vis = gen.clean_rows(gen.make_csv(ctx.seed))
    vr, ve, d = score(exp_vis, ctx.read_text("clean.csv"))
    if d:
        details.append("visible: " + d)

    hidden_text = gen.make_csv(hidden_seed(ctx.seed))
    exp_hid = gen.clean_rows(hidden_text)
    sr = se = 0.0
    if ctx.exists("clean.py"):
        with ctx.scratch({"_hidden_raw.csv": hidden_text}) as d2:
            res = ctx.exec(["python3", "clean.py", "_hidden_raw.csv", "_hidden_out.csv"], cwd=d2, timeout=20)
            try:
                with open(d2 + "/_hidden_out.csv", "r", encoding="utf-8", newline="") as fh:
                    out = fh.read()
            except OSError:
                out = None
                details.append("hidden: no output (exit %d) %s" % (res.exit_code, res.output[-300:]))
        if out is not None:
            sr, se, d = score(exp_hid, out)
            if d:
                details.append("hidden: " + d)
    else:
        details.append("clean.py missing")
    return {"checks": {"visible_rows": vr, "visible_exact": ve, "script_rows": sr, "script_exact": se},
            "detail": " | ".join(details) or "ok"}
