"""GRPO-ready JSONL export. (Export only: this repo does not train anything.)"""
from __future__ import annotations

import json
from typing import Dict, List

from . import reward
from .types import Trajectory


def export_records(trajs: List[Trajectory], reward_key: str = "reward_binary", std_norm: bool = True) -> List[Dict]:
    out = []
    for gid, grp in reward.group_by_instance(trajs).items():
        rs = [getattr(t, reward_key) for t in grp]
        adv = reward.group_advantages(rs, std_norm=std_norm)
        signal = reward.group_has_signal(rs)
        for t, a in zip(grp, adv):
            prompt = [m for m in t.messages[:2]] if t.messages else [
                {"role": "user", "content": t.instruction}]
            out.append({
                "group_id": "%s:%d" % (t.task_id, t.seed),
                "tid": t.tid,
                "task_id": t.task_id,
                "seed": t.seed,
                "attempt": t.attempt,
                "model": t.model,
                "prompt": prompt,
                "messages": t.messages,
                "reward_binary": t.reward_binary,
                "reward_partial": t.reward_partial,
                "reward_used": reward_key,
                "advantage": a,
                "skip": not signal,
                "flags": t.flags,
            })
    return out


def write_jsonl(records: List[Dict], path: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
