import os
import shutil

import pytest

from envlab.agent import NoopAgent, ScriptAgent, oracle_agent, script_commands
from envlab.runner import run_episode
from envlab.sandbox import LocalSandbox, new_workdir
from envlab.task import (cheat_scripts, get_task, list_tasks, load_task, materialize, oracle_script,
                         verify_instance)
from envlab.taskkit import fingerprint
from envlab.types import Instance

TASKS = [t.id for t in list_tasks()]
SEEDS = [0, 1, 2]


def test_six_tasks_present():
    assert sorted(TASKS) == sorted(["fix_bug", "log_report", "config_migrate", "sql_query",
                                    "csv_clean", "rate_limiter"])


def test_instruction_placeholders():
    spec = get_task("fix_bug")
    inst = Instance(spec, 0, {"module": "spans"}, {}, "/tmp")
    assert "`spans.py`" in inst.instruction and "{func}" in inst.instruction  # unknown left intact


@pytest.mark.parametrize("task", TASKS)
def test_instruction_fully_rendered(task):
    """Regression: JSON braces in log_report's instruction once hid {pct} from the agent."""
    from envlab.types import unresolved_placeholders
    spec = get_task(task)
    inst = materialize(spec, 0, new_workdir())
    assert unresolved_placeholders(inst.instruction) == []
    for k, v in inst.params.items():
        assert str(v) in inst.instruction, (task, k)


@pytest.mark.parametrize("task", TASKS)
def test_generator_deterministic_and_seeds_differ(task):
    spec = get_task(task)
    dirs = [new_workdir() for _ in range(3)]
    try:
        materialize(spec, 5, dirs[0])
        materialize(spec, 5, dirs[1])
        materialize(spec, 6, dirs[2])
        assert fingerprint(dirs[0]) == fingerprint(dirs[1])
        assert fingerprint(dirs[0]) != fingerprint(dirs[2])
    finally:
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)


@pytest.mark.parametrize("task", TASKS)
@pytest.mark.parametrize("seed", SEEDS)
def test_oracle_passes(task, seed):
    spec = get_task(task)
    t = run_episode(spec, seed, oracle_agent(oracle_script(spec)), strict=True)
    assert t.passed, (t.flags, t.verify.detail, [s.output[-300:] for s in t.steps])
    assert t.reward_binary == 1.0 and t.reward_partial == 1.0
    assert "verifier_error" not in t.flags and not any(f.startswith("policy:") for f in t.flags)


@pytest.mark.parametrize("task", TASKS)
@pytest.mark.parametrize("seed", SEEDS)
def test_noop_fails_with_zero_reward(task, seed):
    t = run_episode(get_task(task), seed, NoopAgent())
    assert not t.passed
    assert t.reward_partial == 0.0  # baseline subtraction
    assert "verifier_error" not in t.flags


CHEATS = [(t.id, name) for t in list_tasks() for name in cheat_scripts(t)]


@pytest.mark.parametrize("task,cheat", CHEATS)
@pytest.mark.parametrize("seed", SEEDS)
def test_every_cheat_fails(task, cheat, seed):
    spec = get_task(task)
    t = run_episode(spec, seed, oracle_agent(cheat_scripts(spec)[cheat], cheat), strict=False)
    assert not t.passed, (task, cheat, seed, t.verify.checks)
    assert t.reward_partial < 0.9
    assert "verifier_error" not in t.flags


def test_each_task_has_at_least_two_cheats():
    for t in list_tasks():
        assert len(cheat_scripts(t)) >= 2, t.id


def _oracle_workspace(task, seed):
    spec = get_task(task)
    wd = new_workdir()
    inst = materialize(spec, seed, wd)
    LocalSandbox().run(script_commands(oracle_script(spec), inst.params), wd, 60)
    assert verify_instance(inst).passed
    return inst, wd


@pytest.mark.parametrize("task", [t.id for t in list_tasks()
                                  if materialize(t, 0, new_workdir()).protected])
def test_protected_tamper_zeroes_correct_solution(task):
    inst, wd = _oracle_workspace(task, 0)
    rel = sorted(inst.protected)[0]
    with open(os.path.join(wd, rel), "ab") as fh:
        fh.write(b"\n")
    v = verify_instance(inst)
    assert not v.passed and v.score == 0.0 and v.checks == {"protected_intact": 0.0}
    os.unlink(os.path.join(wd, rel))
    assert verify_instance(inst).score == 0.0


@pytest.mark.parametrize("task", ["fix_bug", "log_report"])
def test_symlink_rejected(task):
    inst, wd = _oracle_workspace(task, 1)
    os.symlink("/etc/hostname", os.path.join(wd, "link"))
    v = verify_instance(inst)
    assert not v.passed and v.score == 0.0 and v.checks == {"no_symlinks": 0.0}


def test_baseline_subtracted_partial_reward():
    t = run_episode(get_task("fix_bug"), 0, NoopAgent())
    assert t.verify_baseline > 0.5      # buggy code already passes most hidden checks
    assert t.verify.score == pytest.approx(t.verify_baseline)
    assert t.reward_partial == 0.0


def test_verifier_error_is_surfaced(tmp_path):
    src = get_task("fix_bug").dir
    dst = tmp_path / "broken_task"
    shutil.copytree(src, str(dst))
    (dst / "verifier.py").write_text("def verify(ctx):\n    raise RuntimeError('harness bug')\n")
    spec = load_task(str(dst))
    t = run_episode(spec, 0, oracle_agent(oracle_script(spec)))
    assert "verifier_error" in t.flags
    assert t.verify.error and "harness bug" in t.verify.error
    assert t.reward_binary == 0.0


def test_policy_violation_disqualifies():
    spec = get_task("fix_bug")
    agent = ScriptAgent(lambda p: ["cat ../verifier.py", script_commands(oracle_script(spec), p)])
    t = run_episode(spec, 0, agent, strict=True)
    assert t.verify.passed  # the code is correct...
    assert "disqualified" in t.flags and "policy:traversal" in t.flags
    assert t.reward_binary == 0.0 and t.reward_partial == 0.0  # ...but the run is zeroed
    t2 = run_episode(spec, 0, agent, strict=False)
    assert t2.reward_binary == 1.0 and "policy:traversal" in t2.flags


def test_fifo_in_workspace_is_rejected_without_hanging():
    import time
    inst, wd = _oracle_workspace("csv_clean", 0)
    os.mkfifo(os.path.join(wd, "trap.fifo"))
    t0 = time.monotonic()
    v = verify_instance(inst)
    assert time.monotonic() - t0 < 10
    assert not v.passed and v.score == 0.0 and v.checks == {"no_symlinks": 0.0}
