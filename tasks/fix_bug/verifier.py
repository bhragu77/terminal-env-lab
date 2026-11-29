"""fix_bug verifier: ignores the agent's tests; calls the function on hidden
inputs in a subprocess and compares against the reference in THIS process."""
import copy

SNIPPET = r'''
import importlib
M = importlib.import_module(%(module)r)
F = getattr(M, %(func)r)
cases = payload()  # read only after agent code is imported
out = []
for arg in cases:
    try:
        r = F(arg)
        out.append({"ok": True, "out": [[int(v) for v in pair] for pair in r], "after": arg})
    except BaseException as e:
        out.append({"ok": False, "err": repr(e)[:200]})
RESULT = out
'''


def verify(ctx):
    module, func = ctx.params["module"], ctx.params["func"]
    if not ctx.exists(module + ".py"):
        return {"checks": {c: 0.0 for c in ["empty", "single", "touching", "unsorted",
                                             "nested", "random", "immutable"]},
                "detail": "%s.py missing" % module}
    cats = ctx.gen.hidden_cases(ctx.seed)
    names = list(cats.keys())
    flat, index = [], []
    for name in names:
        for case in cats[name]:
            flat.append(copy.deepcopy(case))
            index.append(name)
    res = ctx.run_py(SNIPPET % {"module": module, "func": func}, payload=flat, timeout=20)
    if not res.ok:
        checks = {n: 0.0 for n in names}
        checks["immutable"] = 0.0
        return {"checks": checks, "detail": "agent code failed: %s %s" % (res.error, res.output[-500:])}

    got = res.value
    per = {n: [0, 0] for n in names}
    imm_ok = imm_n = 0
    fails = []
    for case, name, g in zip(flat, index, got):
        per[name][1] += 1
        expected = ctx.gen.reference_merge(case)
        if g.get("ok") and g.get("out") == expected:
            per[name][0] += 1
        elif len(fails) < 3:
            fails.append("%s: in=%s expected=%s got=%s" % (name, case, expected, g.get("out", g.get("err"))))
        if g.get("ok") and len(case) >= 2:
            imm_n += 1
            if g.get("after") == case:
                imm_ok += 1
    checks = {n: per[n][0] / float(per[n][1]) for n in names}
    checks["immutable"] = imm_ok / float(imm_n) if imm_n else 0.0
    return {"checks": checks, "detail": "; ".join(fails) or "all hidden cases correct"}
