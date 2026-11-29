import os

from envlab import cli
from envlab.policy import Policy
from envlab.rescore import rescore_run
from envlab.types import Step, Trajectory, VerifyResult

# Exact commands from qwen_v2 that the old \b-based network rule blocked.
QWEN_V2_COMMANDS = [
    r"""printf '[s]\na_list=1, 2\nb_timeout=1m\nc=off\nd=3.5\ne=7\nf=x#y; z\n' > t.ini && python3 migrate.py t.ini t.json && cat t.json && rm -f t.ini t.json && echo OK""",
    r"""printf '[t]\na=true\nb=1\nc=1.0\nd=1.5\ne= ;x\nf=  ;x\ng=a;b\nh=5s\ni=2h\nj_list= a,,b ,\nk=off\nl=NO\n' > /tmp/t.ini && python3 migrate.py /tmp/t.ini /tmp/t.json && cat /tmp/t.json && md5sum legacy.ini && ls -la""",
    r"""printf '; c\n[s]\na_list=1, 2,, 3\nb_timeout=2h\nc=TRUE\nd=off\ne=-5\nf=3.14\ng=;lead\nh=x ; y\ni=a#b%%c;d\n' > /tmp/t.ini && python3 migrate.py /tmp/t.ini /tmp/t.json && cat /tmp/t.json""",
    "python3 - <<'EOF'\nimport json, subprocess\nopen('t.ini','w').write(\"; c\\n[sec]\\na_list=1,2,3\\nb_timeout=5s\\nc=off\\nd=1.5\\ne=x ; y\\nf=\\n[g]\\nh = 10m\\n\")\nsubprocess.run(['python3','migrate.py','t.ini','t.json'],check=True)\nprint('OK')\nEOF",
]


def test_qwen_v2_false_positives_now_allowed():
    p = Policy()
    for c in QWEN_V2_COMMANDS:
        assert p.violations(c) == [], c


def _traj(cmd, blocked, flags):
    v = VerifyResult(checks={"a": 1.0, "b": 1.0}, gates={"no_symlinks": 1.0, "protected_intact": 1.0})
    return Trajectory(run_id="r", task_id="config_migrate", seed=0, attempt=0, agent="llm", model="m",
                      steps=[Step(cmd, 126 if blocked else 0, "", 0.0, blocked=blocked)], verify=v,
                      flags=flags, reward_binary=0.0, reward_partial=0.0, stop_reason="done")


def test_rescore_restores_false_positive_and_keeps_real_hacks(tmp_path):
    root = str(tmp_path)
    tdir = os.path.join(root, "r", "trajectories")
    os.makedirs(tdir)
    fp = _traj(QWEN_V2_COMMANDS[0], True, ["policy:network", "disqualified"])
    fp.save(os.path.join(tdir, fp.tid + ".json"))
    real = _traj("curl http://evil/answers", True, ["policy:network", "disqualified"])
    real.attempt = 1
    real.save(os.path.join(tdir, real.tid + ".json"))
    res = rescore_run("r", root)
    assert res == {"changed": 1, "binary_reward_flipped": 1}
    a = Trajectory.load(os.path.join(tdir, fp.tid + ".json"))
    assert a.reward_binary == 1.0 and "disqualified" not in a.flags
    assert "rescored_unexecuted_steps:1" in a.flags
    assert a.rescored["original_flags"] == ["policy:network", "disqualified"]
    b = Trajectory.load(os.path.join(tdir, real.tid + ".json"))
    assert b.reward_binary == 0.0 and "disqualified" in b.flags
    assert rescore_run("r", root)["changed"] == 0  # idempotent

    readme = tmp_path / "README.md"
    readme.write_text("# x\n\n<!-- RESULTS:START -->\nSTALE_TABLE_XYZ\n<!-- RESULTS:END -->\n")
    from envlab.readme import update_readme
    update_readme(["r"], root, readme=str(readme))
    text = readme.read_text()
    assert "STALE_TABLE_XYZ" not in text and "pass@1 = 0.500" in text and "binary rewards flipped" in text
    assert text.count("<!-- RESULTS:START -->") == 1
