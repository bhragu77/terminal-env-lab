import os

from envlab import reward
from envlab.agent import NoopAgent
from envlab.evalrun import load_trajectories, run_grid, summarize
from envlab.export import export_records
from envlab.types import Trajectory

from flaky_agent import AttemptSeededFlaky


def test_resumable_run(tmp_path):
    root = str(tmp_path)
    r1 = run_grid("r", lambda: NoopAgent(), tasks=["log_report"], seeds=1, attempts=3, workers=2,
                  root=root, verbose=False)
    assert r1 == {"ran": 3, "skipped": 0, "errors": 0}
    tdir = os.path.join(root, "r", "trajectories")
    victim = os.path.join(tdir, "log_report__s0__a1.json")
    os.unlink(victim)
    r2 = run_grid("r", lambda: NoopAgent(), tasks=["log_report"], seeds=1, attempts=3, workers=2,
                  root=root, verbose=False)
    assert r2 == {"ran": 1, "skipped": 2, "errors": 0}
    t = Trajectory.load(victim)
    assert t.tid == "log_report__s0__a1"
    assert len(load_trajectories("r", root)) == 3


def test_flaky_agent_gives_signal_and_advantages(tmp_path):
    root = str(tmp_path)
    AttemptSeededFlaky.reset()
    run_grid("f", lambda: AttemptSeededFlaky(passes=1, period=2), tasks=["fix_bug", "rate_limiter"], seeds=3, attempts=6,
             workers=4, root=root, verbose=False)
    trajs = load_trajectories("f", root)
    s = summarize(trajs)
    for task in ("fix_bug", "rate_limiter"):
        st = s["tasks"][task]
        assert abs(st["pass@1"] - 0.5) < 1e-9  # exactly half of every group passes
        assert abs(st["pass@k"]["2"] - 0.8) < 1e-9  # 1 - C(3,2)/C(6,2) = 0.8
        assert st["pass@k"]["4"] >= st["pass@k"]["2"] >= st["pass@1"]
        lo, hi = st["pass@1_ci"]
        assert lo - 1e-9 <= st["pass@1"] <= hi + 1e-9
        assert st["learnable_groups_binary"] > 0
    recs = export_records(trajs)
    for gid in set(r["group_id"] for r in recs):
        g = [r for r in recs if r["group_id"] == gid]
        rs = [r["reward_binary"] for r in g]
        if reward.group_has_signal(rs):
            assert not any(r["skip"] for r in g)
            assert abs(sum(r["advantage"] for r in g)) < 1e-9
            assert any(r["advantage"] > 0 for r in g)
        else:
            assert all(r["skip"] and r["advantage"] == 0.0 for r in g)
