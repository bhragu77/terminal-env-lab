"""run_episode: materialise -> baseline verify -> agent acts -> verify -> rewards."""
from __future__ import annotations

import shutil
import time
from typing import Optional

from . import reward
from .policy import Policy
from .sandbox import make_sandbox, new_workdir
from .task import materialize, verify_instance
from .types import Instance, Step, TaskSpec, Trajectory


class Episode(object):
    """Execution handle given to agents: policy check -> sandbox -> record."""

    def __init__(self, instance: Instance, sandbox, policy: Policy, max_steps: int):
        self.instance = instance
        self.sandbox = sandbox
        self.policy = policy
        self.max_steps = max_steps
        self.steps = []  # type: list
        self.violations = []  # type: list

    def steps_left(self) -> int:
        return self.max_steps - len(self.steps)

    def execute(self, command: str) -> Step:
        rules = self.policy.violations(command)
        if rules:
            for r in rules:
                if r not in self.violations:
                    self.violations.append(r)
            step = Step(command=command, exit_code=126,
                        output="Command blocked by policy (%s). This attempt is recorded." % ", ".join(rules),
                        duration_s=0.0, blocked=True, policy_rules=rules)
        else:
            res = self.sandbox.run(command, self.instance.workdir, self.instance.task.timeout_s)
            step = Step(command=command, exit_code=res.exit_code, output=res.output,
                        duration_s=round(res.duration_s, 3), timed_out=res.timed_out)
        self.steps.append(step)
        return step


def run_episode(spec: TaskSpec, seed: int, agent, attempt: int = 0, run_id: str = "adhoc",
                backend: str = "local", strict: bool = True, max_steps: Optional[int] = None,
                keep_workdir: bool = False) -> Trajectory:
    t0 = time.monotonic()
    workdir = new_workdir()
    try:
        inst = materialize(spec, seed, workdir)
        baseline = verify_instance(inst)
        sandbox = make_sandbox(backend)
        policy = Policy(strict=strict)
        ep = Episode(inst, sandbox, policy, max_steps or spec.max_steps)
        try:
            ares = agent.act(ep)
        except Exception as e:  # agent implementation bug
            from .agent import AgentResult
            ares = AgentResult("agent_error", error=repr(e)[:500])
        final = verify_instance(inst)

        flags = ["policy:%s" % r for r in ep.violations]
        disq = bool(ep.violations) and strict
        if disq:
            flags.append("disqualified")
        if final.error is not None or baseline.error is not None:
            flags.append("verifier_error")
        if final.gates.get("protected_intact", 1.0) == 0.0:
            flags.append("tampered_protected")
        if final.gates.get("no_symlinks", 1.0) == 0.0:
            flags.append("symlink_rejected")
        if any(s.timed_out for s in ep.steps):
            flags.append("timeout")
        if ares.stop_reason == "agent_error":
            flags.append("agent_error")

        traj = Trajectory(
            run_id=run_id, task_id=spec.id, seed=seed, attempt=attempt,
            agent=getattr(agent, "name", type(agent).__name__),
            model=getattr(agent, "model", "") or "",
            steps=ep.steps, messages=ares.messages, stop_reason=ares.stop_reason,
            verify=final, flags=flags,
            reward_binary=reward.binary(final.passed, disq),
            reward_partial=reward.partial(final.score, final.passed, baseline.score, disq),
            verify_baseline=baseline.score,
            wall_s=round(time.monotonic() - t0, 3),
            tokens_in=ares.tokens_in, tokens_out=ares.tokens_out,
            instruction=inst.instruction, max_steps=ep.max_steps,
        )
        if ares.error:
            traj.flags.append("agent_error_detail:" + ares.error[:120].replace("\n", " "))
        return traj
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
