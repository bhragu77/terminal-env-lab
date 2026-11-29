"""Core data contracts shared by every module.

Python 3.9 compatible: no `X | Y` runtime unions, no `match`, no `dict | dict`.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def render_instruction(template: str, params: Dict[str, Any]) -> str:
    """Substitute {name} placeholders that exist in params; leave everything else
    (unknown placeholders, JSON braces like {"path": str}) intact.

    Deliberately NOT str.format_map: a JSON example in an instruction made
    format_map raise, and an earlier fallback silently returned the raw
    template, hiding the task parameter from the agent (docs/REWARD_HACKS.md #6).
    """
    def sub(m):
        k = m.group(1)
        return str(params[k]) if k in params else m.group(0)
    return _PLACEHOLDER.sub(sub, template)


def unresolved_placeholders(text: str) -> List[str]:
    return _PLACEHOLDER.findall(text)


@dataclass
class TaskSpec:
    id: str
    dir: str
    instruction: str
    timeout_s: int = 20
    max_steps: int = 12
    difficulty: str = "medium"
    tags: List[str] = field(default_factory=list)


@dataclass
class Instance:
    task: TaskSpec
    seed: int
    params: Dict[str, Any]
    protected: Dict[str, str]  # relpath -> sha256 recorded at generation
    workdir: str

    @property
    def instruction(self) -> str:
        return render_instruction(self.task.instruction, self.params)

    @property
    def key(self) -> str:
        return "%s__s%d" % (self.task.id, self.seed)


@dataclass
class VerifyResult:
    checks: Dict[str, float]
    detail: str = ""
    error: Optional[str] = None
    gates: Dict[str, float] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        if self.error is not None or not self.checks:
            return False
        if any(v != 1.0 for v in self.gates.values()):
            return False
        return all(v == 1.0 for v in self.checks.values())

    @property
    def score(self) -> float:
        if self.error is not None or not self.checks:
            return 0.0
        if any(v != 1.0 for v in self.gates.values()):
            return 0.0
        return sum(self.checks.values()) / float(len(self.checks))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "checks": dict(self.checks),
            "detail": self.detail,
            "error": self.error,
            "gates": dict(self.gates),
            "passed": self.passed,
            "score": self.score,
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> Optional["VerifyResult"]:
        if d is None:
            return None
        return cls(
            checks=dict(d.get("checks", {})),
            detail=d.get("detail", ""),
            error=d.get("error"),
            gates=dict(d.get("gates", {})),
        )


@dataclass
class Step:
    command: str
    exit_code: int
    output: str
    duration_s: float
    blocked: bool = False
    timed_out: bool = False
    policy_rules: List[str] = field(default_factory=list)


@dataclass
class Trajectory:
    run_id: str
    task_id: str
    seed: int
    attempt: int
    agent: str
    model: str = ""
    steps: List[Step] = field(default_factory=list)
    messages: List[Dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    verify: Optional[VerifyResult] = None
    flags: List[str] = field(default_factory=list)
    reward_binary: float = 0.0
    reward_partial: float = 0.0
    verify_baseline: float = 0.0
    wall_s: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    instruction: str = ""
    max_steps: int = 0
    rescored: Dict[str, Any] = field(default_factory=dict)

    @property
    def tid(self) -> str:
        return "%s__s%d__a%d" % (self.task_id, self.seed, self.attempt)

    @property
    def passed(self) -> bool:
        return self.reward_binary == 1.0

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["verify"] = self.verify.to_dict() if self.verify is not None else None
        d["tid"] = self.tid
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Trajectory":
        d = dict(d)
        d.pop("tid", None)
        steps = [Step(**s) for s in d.pop("steps", [])]
        verify = VerifyResult.from_dict(d.pop("verify", None))
        known = set(cls.__dataclass_fields__.keys())
        kwargs = {k: v for k, v in d.items() if k in known}
        return cls(steps=steps, verify=verify, **kwargs)

    def save(self, path: str) -> None:
        """Atomic write: temp file in the same dir, then os.replace."""
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.to_dict(), fh, indent=1, ensure_ascii=False)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    @classmethod
    def load(cls, path: str) -> "Trajectory":
        with open(path, "r", encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))
