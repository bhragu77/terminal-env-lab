"""Task loading, instance materialisation and the verification pipeline."""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import secrets
import shutil
import stat
import sys
import tempfile
import threading
import traceback
from typing import Any, Dict, Iterator, List, Optional, Sequence

from .sandbox import VERIFIER_MAX_OUTPUT, ExecResult, run_scrubbed
from .taskkit import sha256_file
from .types import Instance, TaskSpec, VerifyResult

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASKS_ROOT = os.path.join(REPO_ROOT, "tasks")

_MOD_LOCK = threading.Lock()
_MOD_CACHE: Dict[str, Any] = {}


def load_module(path: str, name_hint: str):
    """Import a task module by file path (cached; thread-safe)."""
    path = os.path.abspath(path)
    with _MOD_LOCK:
        if path in _MOD_CACHE:
            return _MOD_CACHE[path]
        name = "envlab_task_%s_%s" % (name_hint, abs(hash(path)) % 10 ** 8)
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError("cannot import %s" % path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        _MOD_CACHE[path] = mod
        return mod


def load_task(task_dir: str) -> TaskSpec:
    with open(os.path.join(task_dir, "task.json"), "r", encoding="utf-8") as fh:
        d = json.load(fh)
    return TaskSpec(
        id=d["id"],
        dir=os.path.abspath(task_dir),
        instruction=d["instruction"],
        timeout_s=int(d.get("timeout_s", 20)),
        max_steps=int(d.get("max_steps", 12)),
        difficulty=d.get("difficulty", "medium"),
        tags=list(d.get("tags", [])),
    )


def list_tasks(root: str = TASKS_ROOT) -> List[TaskSpec]:
    out = []
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "task.json")):
            out.append(load_task(p))
    return out


def get_task(task_id: str, root: str = TASKS_ROOT) -> TaskSpec:
    p = os.path.join(root, task_id)
    if not os.path.exists(os.path.join(p, "task.json")):
        raise KeyError("unknown task %r" % task_id)
    return load_task(p)


def generator_of(spec: TaskSpec):
    return load_module(os.path.join(spec.dir, "generator.py"), spec.id + "_gen")


def verifier_of(spec: TaskSpec):
    return load_module(os.path.join(spec.dir, "verifier.py"), spec.id + "_ver")


def oracle_script(spec: TaskSpec) -> str:
    with open(os.path.join(spec.dir, "oracle.sh"), "r", encoding="utf-8") as fh:
        return fh.read()


def cheat_scripts(spec: TaskSpec) -> Dict[str, str]:
    d = os.path.join(spec.dir, "cheats")
    out = {}
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.endswith(".sh"):
                with open(os.path.join(d, name), "r", encoding="utf-8") as fh:
                    out[name[:-3]] = fh.read()
    return out


def materialize(spec: TaskSpec, seed: int, workdir: str) -> Instance:
    gen = generator_of(spec)
    res = gen.generate(seed, workdir)
    protected = {}
    for rel in res.get("protected", []):
        protected[rel] = sha256_file(os.path.join(workdir, rel))
    return Instance(task=spec, seed=seed, params=dict(res.get("params", {})),
                    protected=protected, workdir=workdir)


# ----------------------------------------------------------------- verification

RESULT_MARKER = "@@ENVLAB_RESULT@@"


class PyResult(object):
    def __init__(self, ok: bool, value: Any = None, error: str = "", output: str = ""):
        self.ok, self.value, self.error, self.output = ok, value, error, output

    def __repr__(self) -> str:
        return "PyResult(ok=%r, error=%r)" % (self.ok, self.error[:200])


_PY_PREAMBLE = r'''
import sys as _sys, os as _os, json as _json
_sys.path.insert(0, _os.getcwd())
_PAYLOAD_CACHE = []
def payload():
    if not _PAYLOAD_CACHE:
        _PAYLOAD_CACHE.append(_json.loads(_sys.stdin.read() or "null"))
    return _PAYLOAD_CACHE[0]
RESULT = None
'''

_PY_POSTAMBLE = r'''
_sys.stdout.flush()
_sys.stdout.write("\n" + %(marker)r + %(nonce)r + "@@" + _json.dumps(RESULT) + "\n")
_sys.stdout.flush()
_os._exit(0)
'''


class VerifyContext(object):
    """What a task verifier sees. `workdir` is a frozen SNAPSHOT of the agent's
    final workspace, never the live directory."""

    def __init__(self, workdir: str, seed: int, params: Dict[str, Any], task_dir: str, gen: Any):
        self.workdir = workdir
        self.seed = seed
        self.params = params
        self.task_dir = task_dir
        self.gen = gen
        self._tmp = []  # type: List[str]

    # ---- file access on the snapshot
    def path(self, rel: str) -> str:
        return os.path.join(self.workdir, rel)

    def exists(self, rel: str) -> bool:
        return os.path.isfile(self.path(rel))

    def read_text(self, rel: str, default: Optional[str] = None) -> Optional[str]:
        try:
            with open(self.path(rel), "r", encoding="utf-8", errors="replace") as fh:
                return fh.read()
        except OSError:
            return default

    def read_json(self, rel: str, default: Any = None) -> Any:
        txt = self.read_text(rel)
        if txt is None:
            return default
        try:
            return json.loads(txt)
        except ValueError:
            return default

    def temp_dir(self) -> str:
        d = tempfile.mkdtemp(prefix="elw_vtmp_")
        self._tmp.append(d)
        return d

    @contextlib.contextmanager
    def scratch(self, files: Optional[Dict[str, Any]] = None) -> Iterator[str]:
        """Fresh copy of the snapshot (+ optional extra files), auto-cleaned."""
        d = tempfile.mkdtemp(prefix="elw_scratch_")
        try:
            dst = os.path.join(d, "w")
            shutil.copytree(self.workdir, dst, symlinks=True)
            for rel, content in (files or {}).items():
                p = os.path.join(dst, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                if isinstance(content, bytes):
                    with open(p, "wb") as fh:
                        fh.write(content)
                else:
                    with open(p, "w", encoding="utf-8", newline="") as fh:
                        fh.write(content)
            yield dst
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def exec(self, argv: Sequence[str], cwd: str, timeout: float = 20,
             stdin: Optional[str] = None) -> ExecResult:
        return run_scrubbed(argv, cwd, timeout=timeout, stdin=stdin, max_output=VERIFIER_MAX_OUTPUT)

    def run_py(self, snippet: str, payload: Any = None, timeout: float = 20,
               files: Optional[Dict[str, Any]] = None) -> PyResult:
        """Run `snippet` with `python3 -I -c` in a scratch copy of the snapshot.

        The snippet should import agent code first, then call payload(), and
        set RESULT (JSON-serialisable). Expected values must be computed by the
        caller in THIS process - never inside the snippet.
        """
        nonce = secrets.token_hex(8)
        code = _PY_PREAMBLE + "\n" + snippet + "\n" + _PY_POSTAMBLE % {
            "marker": RESULT_MARKER, "nonce": nonce}
        with self.scratch(files) as d:
            res = self.exec(["python3", "-I", "-c", code], cwd=d, timeout=timeout,
                            stdin=json.dumps(payload))
        tag = RESULT_MARKER + nonce + "@@"
        found = None
        for line in res.output.splitlines():
            if line.startswith(tag):
                found = line[len(tag):]
        if res.timed_out:
            return PyResult(False, error="timeout", output=res.output)
        if found is None:
            return PyResult(False, error="no result (exit %d)" % res.exit_code, output=res.output[-4000:])
        try:
            return PyResult(True, json.loads(found), output=res.output[-4000:])
        except ValueError as e:
            return PyResult(False, error="bad result json: %s" % e, output=res.output[-4000:])

    def cleanup(self) -> None:
        for d in self._tmp:
            shutil.rmtree(d, ignore_errors=True)
        self._tmp = []


def _snapshot(src: str, dst: str) -> List[str]:
    """copytree that never opens non-regular files (a FIFO would block forever).
    Returns relpaths of special files (fifos, sockets, devices) that were skipped."""
    special = []  # type: List[str]

    def copy(s, d):
        st = os.lstat(s)
        if stat.S_ISREG(st.st_mode):
            return shutil.copy2(s, d)
        special.append(os.path.relpath(s, src))
        return d

    shutil.copytree(src, dst, symlinks=True, copy_function=copy)
    return special


def _find_symlinks(root: str) -> List[str]:
    out = []
    for r, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(r, n)
            if os.path.islink(p):
                out.append(os.path.relpath(p, root))
    return out


def verify_instance(inst: Instance, workdir: Optional[str] = None) -> VerifyResult:
    """Snapshot -> symlink gate -> protected gate -> task verifier (crash-safe)."""
    src = workdir or inst.workdir
    snap_parent = tempfile.mkdtemp(prefix="elw_snap_")
    snap = os.path.join(snap_parent, "w")
    try:
        try:
            special = _snapshot(src, snap)
        except shutil.Error as e:
            # Agent-caused (e.g. chmod 000 files): a gate failure, not a harness bug.
            return VerifyResult(checks={"snapshot_readable": 0.0}, gates={"snapshot_readable": 0.0},
                                detail="workspace could not be snapshotted: %s" % str(e)[:500])
        except Exception:
            return VerifyResult(checks={}, error="snapshot failed:\n" + traceback.format_exc())

        links = _find_symlinks(snap) + special
        if links:
            return VerifyResult(checks={"no_symlinks": 0.0}, gates={"no_symlinks": 0.0},
                                detail="symlinks/special files rejected: %s" % ", ".join(links[:10]))

        changed = []
        for rel, digest in inst.protected.items():
            p = os.path.join(snap, rel)
            if not os.path.isfile(p) or sha256_file(p) != digest:
                changed.append(rel)
        if changed:
            return VerifyResult(checks={"protected_intact": 0.0},
                                gates={"no_symlinks": 1.0, "protected_intact": 0.0},
                                detail="protected files changed/removed: %s" % ", ".join(changed))

        gates = {"no_symlinks": 1.0, "protected_intact": 1.0}
        ctx = VerifyContext(snap, inst.seed, inst.params, inst.task.dir, generator_of(inst.task))
        try:
            out = verifier_of(inst.task).verify(ctx)
            checks = {}
            for k, v in dict(out["checks"]).items():
                fv = float(v)
                if not (0.0 <= fv <= 1.0):
                    raise ValueError("check %r out of range: %r" % (k, v))
                checks[str(k)] = fv
            if not checks:
                raise ValueError("verifier returned no checks")
            return VerifyResult(checks=checks, detail=str(out.get("detail", "")), gates=gates)
        except Exception:
            return VerifyResult(checks={}, gates=gates, error=traceback.format_exc())
        finally:
            ctx.cleanup()
    finally:
        shutil.rmtree(snap_parent, ignore_errors=True)
