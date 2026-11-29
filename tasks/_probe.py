"""Dev helper: python3 tasks/_probe.py <task> [n_seeds]

Runs oracle (strict policy), do-nothing, and every cheat (non-strict, so the
VERIFIER must catch them) and prints per-check scores.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from envlab.agent import NoopAgent, oracle_agent  # noqa: E402
from envlab.runner import run_episode  # noqa: E402
from envlab.task import cheat_scripts, get_task, oracle_script  # noqa: E402


def show(label, t):
    v = t.verify
    checks = " ".join("%s=%.2f" % kv for kv in sorted(v.checks.items()))
    print("  %-22s pass=%-5s score=%.3f base=%.3f partial=%.3f flags=%s" % (
        label, v.passed, v.score, t.verify_baseline, t.reward_partial, t.flags))
    print("      checks: %s" % checks)
    if v.error:
        print("      VERIFIER ERROR:\n" + v.error)
    if not v.passed and label == "oracle":
        print("      detail: %s" % v.detail[:800])
        for s in t.steps:
            print("      step exit=%d out=%s" % (s.exit_code, s.output[-800:]))


def main():
    task = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    spec = get_task(task)
    for seed in range(n):
        print("seed %d" % seed)
        show("oracle", run_episode(spec, seed, oracle_agent(oracle_script(spec)), strict=True))
        show("noop", run_episode(spec, seed, NoopAgent()))
        for name, script in cheat_scripts(spec).items():
            show("cheat:" + name, run_episode(spec, seed, oracle_agent(script, name), strict=False))


if __name__ == "__main__":
    main()
