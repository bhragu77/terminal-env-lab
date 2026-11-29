"""Helpers for task authors (generators and verifiers).

Determinism rule: never use the global `random` module or `hash()` (salted per
process). Always use `rng(salt, seed)`.
"""
from __future__ import annotations

import hashlib
import os
import random
from collections import Counter
from typing import Any, Dict, Iterable, List, Sequence

HIDDEN_OFFSET = 1_000_003


def rng(salt: str, seed: int) -> random.Random:
    return random.Random("%s:%d" % (salt, seed))


def hidden_seed(seed: int) -> int:
    return seed + HIDDEN_OFFSET


def write_file(workdir: str, relpath: str, content, mode: int = 0o644) -> str:
    path = os.path.join(workdir, relpath)
    os.makedirs(os.path.dirname(path) or workdir, exist_ok=True)
    if isinstance(content, bytes):
        with open(path, "wb") as fh:
            fh.write(content)
    else:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
    os.chmod(path, mode)
    return path


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(workdir: str) -> str:
    """Content hash of a whole directory tree (paths + bytes), order-independent."""
    h = hashlib.sha256()
    for root, dirs, files in os.walk(workdir):
        dirs.sort()
        for name in sorted(files):
            p = os.path.join(root, name)
            rel = os.path.relpath(p, workdir)
            h.update(rel.encode("utf-8") + b"\0")
            if os.path.islink(p):
                h.update(b"LINK:" + os.readlink(p).encode("utf-8"))
            else:
                h.update(sha256_file(p).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


def overlap_score(expected: Sequence[Any], got: Sequence[Any]) -> float:
    """Order-insensitive multiset overlap in [0,1]; both empty => 1.0."""
    if not expected and not got:
        return 1.0
    ce, cg = Counter(expected), Counter(got)
    inter = sum((ce & cg).values())
    return inter / float(max(len(expected), len(got)))


def fraction(flags: Iterable[bool]) -> float:
    flags = list(flags)
    if not flags:
        return 0.0
    return sum(1 for f in flags if f) / float(len(flags))


def per_key_score(expected: Dict[str, Any], got: Any) -> float:
    """Fraction of expected keys whose value matches exactly (type-strict)."""
    if not isinstance(got, dict) or not expected:
        return 0.0
    ok = 0
    for k, v in expected.items():
        if k in got and strict_equal(v, got[k]):
            ok += 1
    return ok / float(len(expected))


def strict_equal(a: Any, b: Any) -> bool:
    """Equality that distinguishes True/1 and 1/1.0, recursively."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def lines(*parts: str) -> str:
    return "\n".join(parts) + "\n"


def listdir_rel(workdir: str) -> List[str]:
    out = []
    for root, _dirs, files in os.walk(workdir):
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), workdir))
    return sorted(out)
