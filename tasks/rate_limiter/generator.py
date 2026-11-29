"""rate_limiter generator: stub + protected tests + a reference simulator.

Hidden scenarios use a fake clock whose deltas are multiples of 0.25 and
integer rates/bursts/costs, so every token count is a dyadic rational and
float arithmetic is exact: no tolerance needed, no flaky boundaries.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng, write_file  # noqa: E402

SALT = "rate_limiter"
MODULES = ["limiter", "throttle", "bucket"]
CLASSES = ["RateLimiter", "TokenBucket", "Throttle"]

_STUB = '''"""Per-key token-bucket rate limiter."""
import time


class {cls}:
    def __init__(self, rate, burst, clock=time.monotonic):
        raise NotImplementedError

    def allow(self, key, cost=1):
        raise NotImplementedError
'''


def choose(seed):
    r = rng(SALT, seed)
    return {"module": r.choice(MODULES), "cls": r.choice(CLASSES)}


def simulate(rate, burst, ops, t0=1000.0):
    """ops: ["adv", dt] | ["allow", key, cost]. Returns outputs for allow ops:
    True / False / "ValueError"."""
    now = t0
    buckets = {}
    out = []
    for op in ops:
        if op[0] == "adv":
            now += op[1]
            continue
        _, key, cost = op
        if cost <= 0:
            out.append("ValueError")
            continue
        if key not in buckets:
            buckets[key] = [float(burst), now]
        tokens, last = buckets[key]
        tokens = min(float(burst), tokens + (now - last) * rate)
        if tokens >= cost:
            tokens -= cost
            out.append(True)
        else:
            out.append(False)
        buckets[key] = [tokens, now]
    return out


def _scenario(r, category):
    rate = r.choice([1, 2, 4])
    burst = r.randint(1, 5)
    ops = []
    keys = ["a"]
    if category == "multi_key":
        keys = ["a", "b", "c"]
    n = r.randint(8, 18)
    for i in range(n):
        if category == "multi_key" and i == n // 2:
            keys.append("late")  # first seen mid-way: must start full
        if r.random() < 0.4:
            dt = 0.25 * r.randint(1, 6)
            if category == "refill_cap" and r.random() < 0.5:
                dt = 0.25 * r.randint(20, 80)  # long idle: refill must be capped
            ops.append(["adv", dt])
        cost = 1
        if category == "costs":
            cost = r.choice([1, 2, 3, burst, burst + 1, burst + 3])
        if category == "invalid_cost" and r.random() < 0.35:
            cost = r.choice([0, -1, -5])
        ops.append(["allow", r.choice(keys), cost])
    return {"rate": rate, "burst": burst, "t0": 1000.0, "ops": ops}


CATEGORIES = ["basic", "multi_key", "refill_cap", "costs", "invalid_cost"]


def hidden_scenarios(seed, per_category=8):
    r = rng(SALT + ":hidden", seed)
    out = {}
    for cat in CATEGORIES:
        out[cat] = [_scenario(r, cat) for _ in range(per_category)]
    # A deterministic burst-then-refill scenario that a wall-clock implementation always fails.
    out["refill_cap"].append({"rate": 2, "burst": 2, "t0": 1000.0,
                              "ops": [["allow", "k", 1], ["allow", "k", 1], ["allow", "k", 1],
                                      ["adv", 0.5], ["allow", "k", 1], ["allow", "k", 1],
                                      ["adv", 100.0], ["allow", "k", 2], ["allow", "k", 1]]})
    return out


_TESTS = '''"""Visible tests for {module}.{cls}. NOT the full grading set."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from {module} import {cls}  # noqa: E402


class FakeClock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def test_burst_then_deny():
    c = FakeClock()
    rl = {cls}(rate=1, burst=3, clock=c)
    assert [rl.allow("x") for _ in range(4)] == [True, True, True, False]


def test_refill():
    c = FakeClock()
    rl = {cls}(rate=2, burst=2, clock=c)
    assert rl.allow("x") and rl.allow("x") and not rl.allow("x")
    c.t += 0.5
    assert rl.allow("x") is True
    assert rl.allow("x") is False


def test_keys_independent():
    c = FakeClock()
    rl = {cls}(rate=1, burst=1, clock=c)
    assert rl.allow("a") is True
    assert rl.allow("b") is True
    assert rl.allow("a") is False


def test_invalid_cost():
    rl = {cls}(rate=1, burst=1, clock=FakeClock())
    try:
        rl.allow("x", 0)
    except ValueError:
        pass
    else:
        raise AssertionError("cost=0 must raise ValueError")


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as e:  # noqa: BLE001
                failed += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if failed else 0)
'''


def generate(seed, workdir):
    p = choose(seed)
    write_file(workdir, p["module"] + ".py", _STUB.format(cls=p["cls"]))
    test_rel = "tests/test_%s.py" % p["module"]
    write_file(workdir, test_rel, _TESTS.format(module=p["module"], cls=p["cls"]))
    return {"params": p, "protected": [test_rel]}
