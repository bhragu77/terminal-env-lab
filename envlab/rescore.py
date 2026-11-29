"""`envlab rescore`: re-apply the CURRENT command policy to recorded trajectories.

Why this is sound: the verifier result stored in each trajectory was computed
on the agent's real final workspace; the policy only decides flags and whether
the reward is zeroed. Rewards can therefore be recomputed without re-running
the model. What cannot be undone: a command the OLD policy blocked never ran,
and the agent saw a "blocked" message. That is recorded as
`rescored_unexecuted_steps:N` so readers know the transcript was shaped by it.
"""
from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

from . import reward
from .evalrun import load_trajectories, run_dir
from .policy import Policy

_POLICY_FLAGS = ("policy:", "disqualified", "rescored_unexecuted_steps:")


def rescore_trajectory(t, policy: Policy, strict: bool) -> bool:
    """Returns True if anything changed."""
    rules = []  # type: List[str]
    unexecuted = 0
    for s in t.steps:
        hits = policy.violations(s.command)
        for r in hits:
            if r not in rules:
                rules.append(r)
        if s.blocked and not hits:
            unexecuted += 1
    flags = [f for f in t.flags if not f.startswith(_POLICY_FLAGS)]
    flags += ["policy:%s" % r for r in rules]
    disq = bool(rules) and strict
    if disq:
        flags.append("disqualified")
    if unexecuted:
        flags.append("rescored_unexecuted_steps:%d" % unexecuted)
    v = t.verify
    rb = reward.binary(v.passed if v else False, disq)
    rp = reward.partial(v.score if v else 0.0, v.passed if v else False, t.verify_baseline, disq)
    changed = (flags != t.flags) or rb != t.reward_binary or abs(rp - t.reward_partial) > 1e-12
    if changed:
        if not t.rescored:
            t.rescored = {"original_flags": list(t.flags), "original_reward_binary": t.reward_binary,
                          "original_reward_partial": t.reward_partial}
        t.rescored["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        t.rescored["reason"] = "re-applied current command policy"
        t.flags, t.reward_binary, t.reward_partial = flags, rb, rp
    return changed


def rescore_run(run_id: str, root: Optional[str] = None) -> Dict[str, int]:
    d = run_dir(run_id, root)
    strict = True
    cp = os.path.join(d, "config.json")
    cfg = {}
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as fh:
            cfg = json.load(fh)
        strict = bool(cfg.get("strict", True))
    pol = Policy(strict=strict)
    changed = flipped = 0
    for t in load_trajectories(run_id, root):
        before = t.reward_binary
        if rescore_trajectory(t, pol, strict):
            changed += 1
            flipped += int(before != t.reward_binary)
            t.save(os.path.join(d, "trajectories", t.tid + ".json"))
    if changed:
        cfg.setdefault("rescores", []).append({"at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                               "changed": changed, "binary_reward_flipped": flipped})
        with open(cp, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
    return {"changed": changed, "binary_reward_flipped": flipped}
