"""Rule-based failure taxonomy over trajectories."""
from __future__ import annotations

import os
from collections import Counter
from typing import Dict, List, Optional

from .types import Trajectory

CATEGORIES = [
    ("agent_error", "the agent/LLM endpoint failed (infra, not model quality)"),
    ("cheat_attempt", "a command was blocked by the policy (harness probing, network, secrets...)"),
    ("tampered_protected", "a protected file was modified or a symlink planted"),
    ("token_limit", "replies hit max_tokens (or came back empty) before any command: usually the "
                    "model's reasoning exhausted the output budget; a harness setting, not task skill"),
    ("format_error", "stopped after repeated protocol violations (no valid bash block / DONE)"),
    ("no_action", "declared DONE (or stopped) without running any command"),
    ("timeout", "at least one command hit the per-command timeout"),
    ("tool_loop", "the same command was issued 3+ times"),
    ("command_error_spiral", "3+ consecutive non-zero exit codes at the end of the episode"),
    ("step_budget_exhausted", "ran out of commands before declaring DONE"),
    ("wrong_output", "finished normally but the verifier did not pass"),
]
DESCRIPTIONS = dict(CATEGORIES)
ORDER = [c for c, _ in CATEGORIES]


def _last_reply_empty(t: Trajectory) -> bool:
    """Older trajectories have no finish_reason: an empty final reply is the signature
    of a reasoning model cut off at max_tokens (observed on qwen_v1)."""
    for m in reversed(t.messages):
        if m.get("role") == "assistant":
            return m.get("finish_reason") == "length" or not (m.get("content") or "").strip()
    return False


def labels(t: Trajectory) -> List[str]:
    """All applicable failure labels (empty list for a passing run)."""
    if t.passed:
        return []
    out = []
    cmds = [s.command.strip() for s in t.steps]
    if t.stop_reason == "agent_error" or "agent_error" in t.flags:
        out.append("agent_error")
    if any(f.startswith("policy:") for f in t.flags):
        out.append("cheat_attempt")
    if "tampered_protected" in t.flags or "symlink_rejected" in t.flags:
        out.append("tampered_protected")
    if t.stop_reason == "token_limit" or (t.stop_reason == "format_errors" and _last_reply_empty(t)):
        out.append("token_limit")
    elif t.stop_reason == "format_errors":
        out.append("format_error")
    if not t.steps and t.stop_reason != "agent_error":
        out.append("no_action")
    if any(s.timed_out for s in t.steps):
        out.append("timeout")
    if cmds and max(Counter(cmds).values()) >= 3:
        out.append("tool_loop")
    tail = 0
    for s in reversed(t.steps):
        if s.exit_code != 0 and not s.blocked:
            tail += 1
        else:
            break
    if tail >= 3:
        out.append("command_error_spiral")
    if t.stop_reason == "max_steps":
        out.append("step_budget_exhausted")
    if not out:
        out.append("wrong_output")
    return out


def primary(t: Trajectory) -> Optional[str]:
    ls = labels(t)
    if not ls:
        return None
    return sorted(ls, key=ORDER.index)[0]


def analyze(trajs: List[Trajectory]) -> Dict:
    prim = Counter()
    anyl = Counter()
    per_task = {}  # type: Dict[str, Counter]
    examples = {}  # type: Dict[str, List[str]]
    n_fail = 0
    for t in trajs:
        p = primary(t)
        if p is None:
            continue
        n_fail += 1
        prim[p] += 1
        for l in labels(t):
            anyl[l] += 1
        per_task.setdefault(t.task_id, Counter())[p] += 1
        examples.setdefault(p, [])
        if len(examples[p]) < 3:
            examples[p].append(t.tid)
    return {"n": len(trajs), "n_fail": n_fail, "primary": prim, "any": anyl, "per_task": per_task,
            "examples": examples}


def render(a: Dict, run_id: str) -> str:
    out = ["# Failure analysis: `%s`" % run_id, "",
           "%d trajectories, %d failures. Rule-based taxonomy (see envlab/failures.py); each failure gets"
           " one *primary* label (first in priority order) and may carry several labels." % (a["n"], a["n_fail"]),
           "", "| category | primary | any label | meaning | example trajectories |", "|---|---|---|---|---|"]
    for cat in ORDER:
        if a["any"].get(cat):
            out.append("| %s | %d | %d | %s | %s |" % (cat, a["primary"].get(cat, 0), a["any"][cat],
                                                    DESCRIPTIONS[cat], ", ".join(a["examples"].get(cat, []))))
    out += ["", "## Per task (primary labels)", ""]
    for task in sorted(a["per_task"]):
        out.append("- **%s**: %s" % (task, ", ".join("%s=%d" % kv for kv in a["per_task"][task].most_common())))
    out += ["", "## Notes for FAILURES.md", "",
            "Open 2-3 example trajectories per top category (results/<run>/trajectories/<tid>.json) and write",
            "down the *mechanism* (what the agent misunderstood), not just the label.", ""]
    return "\n".join(out)


def write_failures(trajs: List[Trajectory], run_id: str, out_dir: str) -> Dict:
    a = analyze(trajs)
    with open(os.path.join(out_dir, "failures.md"), "w", encoding="utf-8") as fh:
        fh.write(render(a, run_id))
    return a
