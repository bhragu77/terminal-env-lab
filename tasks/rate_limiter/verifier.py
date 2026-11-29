"""rate_limiter verifier: drives the agent's class with a fake clock in a
subprocess; expected outputs come from the reference simulator in THIS process."""

SNIPPET = r'''
import importlib
M = importlib.import_module(%(module)r)
C = getattr(M, %(cls)r)
scenarios = payload()  # read only after agent code is imported
results = []
for sc in scenarios:
    now = [sc["t0"]]
    out = []
    try:
        lim = C(sc["rate"], sc["burst"], clock=lambda: now[0])
        for op in sc["ops"]:
            if op[0] == "adv":
                now[0] += op[1]
                continue
            try:
                r = lim.allow(op[1], op[2])
                out.append(r if isinstance(r, bool) else "non-bool:%%r" %% (r,))
            except ValueError:
                out.append("ValueError")
            except Exception as e:
                out.append("error:" + type(e).__name__)
    except Exception as e:
        out.append("init_error:" + type(e).__name__)
    results.append(out)
RESULT = results
'''


def verify(ctx):
    module, cls = ctx.params["module"], ctx.params["cls"]
    cats = ctx.gen.hidden_scenarios(ctx.seed)
    names = list(cats.keys())
    if not ctx.exists(module + ".py"):
        return {"checks": {n: 0.0 for n in names}, "detail": "%s.py missing" % module}
    flat, index = [], []
    for n in names:
        for sc in cats[n]:
            flat.append(sc)
            index.append(n)
    res = ctx.run_py(SNIPPET % {"module": module, "cls": cls}, payload=flat, timeout=20)
    if not res.ok:
        return {"checks": {n: 0.0 for n in names},
                "detail": "agent code failed: %s %s" % (res.error, res.output[-400:])}
    per = {n: [0, 0] for n in names}
    fails = []
    for sc, n, got in zip(flat, index, res.value):
        per[n][1] += 1
        exp = ctx.gen.simulate(sc["rate"], sc["burst"], sc["ops"], sc["t0"])
        if got == exp:
            per[n][0] += 1
        elif len(fails) < 2:
            fails.append("%s: rate=%s burst=%s ops=%s expected=%s got=%s" % (
                n, sc["rate"], sc["burst"], sc["ops"][:6], exp[:6], got[:6]))
    return {"checks": {n: per[n][0] / float(per[n][1]) for n in names},
            "detail": "; ".join(fails) or "all scenarios correct"}
