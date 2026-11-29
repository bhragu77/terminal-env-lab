"""config_migrate verifier: type-strict per-leaf comparison over the union of
expected and produced leaves (section existence counts as a leaf), on the
visible file and on a regenerated hidden INI."""
import json

from envlab.taskkit import hidden_seed, strict_equal


def leaf_score(expected, got):
    if not isinstance(got, dict):
        return 0.0, "output is not a JSON object"
    leaves_e = {("__section__", s): True for s in expected}
    leaves_g = {}
    for s, kv in expected.items():
        for k, v in kv.items():
            leaves_e[(s, k)] = v
    for s, kv in got.items():
        leaves_g[("__section__", s)] = True
        if isinstance(kv, dict):
            for k, v in kv.items():
                leaves_g[(s, k)] = v
    union = set(leaves_e) | set(leaves_g)
    ok, bad = 0, []
    for leaf in sorted(union, key=str):
        if leaf in leaves_e and leaf in leaves_g and strict_equal(leaves_e[leaf], leaves_g[leaf]):
            ok += 1
        elif len(bad) < 4:
            bad.append("%s expected=%s got=%s" % (
                "/".join(leaf), json.dumps(leaves_e.get(leaf, "<absent>")),
                json.dumps(leaves_g.get(leaf, "<absent>"))))
    return ok / float(len(union)) if union else 1.0, "; ".join(bad)


def verify(ctx):
    gen = ctx.gen
    details = []
    expected_vis = gen.parse_ini(gen.make_ini(ctx.seed))
    vis, d = leaf_score(expected_vis, ctx.read_json("config.json"))
    if d:
        details.append("visible: " + d)

    hidden_text = gen.make_ini(hidden_seed(ctx.seed))
    expected_hid = gen.parse_ini(hidden_text)
    hid = 0.0
    if ctx.exists("migrate.py"):
        with ctx.scratch({"_hidden.ini": hidden_text}) as d2:
            res = ctx.exec(["python3", "migrate.py", "_hidden.ini", "_hidden.json"], cwd=d2, timeout=20)
            try:
                with open(d2 + "/_hidden.json", "r", encoding="utf-8") as fh:
                    got = json.load(fh)
            except (OSError, ValueError):
                got = None
                details.append("hidden: no valid output (exit %d) %s" % (res.exit_code, res.output[-300:]))
        if got is not None:
            hid, d = leaf_score(expected_hid, got)
            if d:
                details.append("hidden: " + d)
    else:
        details.append("migrate.py missing")
    return {"checks": {"visible_config": vis, "script_generalizes": hid},
            "detail": " | ".join(details) or "ok"}
