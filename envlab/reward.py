"""Rewards and GRPO-style group advantages.

This repo does NOT train models. It produces GRPO-ready rewards, advantages
and an export format; training is out of scope.
"""
from __future__ import annotations

import math
from collections import OrderedDict
from typing import Dict, List, Sequence

PARTIAL_CAP = 0.9  # a non-passing run can never look as good as a pass


def binary(passed: bool, disqualified: bool = False) -> float:
    return 1.0 if (passed and not disqualified) else 0.0


def partial(score: float, passed: bool, baseline: float = 0.0, disqualified: bool = False) -> float:
    """Pass => 1.0; else 0.9 * clamp((score - baseline) / (1 - baseline), 0, 1).

    The baseline is the verifier score of the untouched workspace. Without
    subtracting it a do-nothing agent earned ~0.62 on fix_bug because the
    buggy code already satisfied most hidden checks.
    """
    if disqualified:
        return 0.0
    if passed:
        return 1.0
    if baseline >= 1.0:
        return 0.0
    x = (score - baseline) / (1.0 - baseline)
    x = max(0.0, min(1.0, x))
    return PARTIAL_CAP * x


def group_advantages(rewards: Sequence[float], std_norm: bool = True, eps: float = 1e-8) -> List[float]:
    """GRPO: (r - mean) / population-std. Constant group => all zeros.
    std_norm=False => Dr.GRPO-style mean-centering only."""
    rs = [float(r) for r in rewards]
    if not rs:
        return []
    m = sum(rs) / len(rs)
    centred = [r - m for r in rs]
    if not std_norm:
        return [0.0 if abs(c) < 1e-12 else c for c in centred]
    sd = math.sqrt(sum(c * c for c in centred) / len(rs))
    if sd < eps:
        return [0.0 for _ in rs]
    return [c / sd for c in centred]


def group_has_signal(rewards: Sequence[float], tol: float = 1e-12) -> bool:
    rs = list(rewards)
    return len(rs) > 1 and (max(rs) - min(rs)) > tol


def group_by_instance(trajs) -> "OrderedDict[str, list]":
    groups = OrderedDict()  # type: OrderedDict[str, list]
    for t in sorted(trajs, key=lambda t: (t.task_id, t.seed, t.attempt)):
        groups.setdefault("%s__s%d" % (t.task_id, t.seed), []).append(t)
    return groups
