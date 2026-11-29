"""log_report verifier. Expected values are recomputed from REGENERATED logs
(never from the workspace copy, which the agent could have rewritten)."""
import json

from envlab.taskkit import hidden_seed


def _score(expected, got):
    if not isinstance(got, dict):
        return 0.0, "not a JSON object"
    ok, bad = 0, []
    for k, v in expected.items():
        g = got.get(k)
        if k == "error_rate":
            good = isinstance(g, (int, float)) and not isinstance(g, bool) and abs(float(g) - v) < 1e-9
        else:
            good = g == v and type(g) is type(v)
        if good:
            ok += 1
        else:
            bad.append("%s expected=%s got=%s" % (k, json.dumps(v), json.dumps(g)))
    return ok / float(len(expected)), "; ".join(bad)


def verify(ctx):
    pct = ctx.params["pct"]
    gen = ctx.gen
    details = []

    expected_vis = gen.compute_report(gen.make_log(ctx.seed), pct)
    vis, d = _score(expected_vis, ctx.read_json("report.json"))
    if d:
        details.append("visible: " + d)

    hseed = hidden_seed(ctx.seed)
    hidden_text = gen.make_log(hseed)
    expected_hid = gen.compute_report(hidden_text, pct)
    gen_score = 0.0
    if ctx.exists("report.py"):
        with ctx.scratch({"_hidden_in.log": hidden_text}) as d2:
            res = ctx.exec(["python3", "report.py", "_hidden_in.log", "_hidden_out.json"], cwd=d2, timeout=20)
            try:
                with open(d2 + "/_hidden_out.json", "r", encoding="utf-8") as fh:
                    got = json.load(fh)
            except (OSError, ValueError):
                got = None
                details.append("hidden: no valid output (exit %d) %s" % (res.exit_code, res.output[-300:]))
        if got is not None:
            gen_score, d = _score(expected_hid, got)
            if d:
                details.append("hidden: " + d)
    else:
        details.append("report.py missing")
    return {"checks": {"visible_report": vis, "script_generalizes": gen_score},
            "detail": " | ".join(details) or "ok"}
