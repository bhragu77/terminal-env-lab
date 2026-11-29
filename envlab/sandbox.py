"""Command execution with a scrubbed environment and resource limits.

LocalSandbox is SOFT isolation: the agent runs as your user, on your
filesystem, with your network. It is protected by a scrubbed environment,
rlimits, a per-command process group that is SIGKILLed afterwards, a fresh
temp workdir, the command policy (a heuristic) and - most importantly - by the
verifier never trusting the workspace. It is NOT a security boundary.

DockerSandbox adds real isolation (no network, read-only root, dropped caps)
but is UNTESTED in this repo's CI: no Docker daemon was available.
"""
from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

AGENT_MAX_OUTPUT = 20_000
VERIFIER_MAX_OUTPUT = 8_000_000  # a 20KB cap once silently truncated verifier results

DEFAULT_LIMITS = {
    "cpu_s": 60,
    "as_bytes": 2 * 1024 ** 3,
    "fsize_bytes": 64 * 1024 ** 2,
    "nofile": 256,
    "nproc": None,  # per-uid limit: off by default (would count all your processes)
}

SAFE_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


@dataclass
class ExecResult:
    exit_code: int
    output: str
    duration_s: float
    timed_out: bool = False
    truncated: bool = False


def scrubbed_env(cwd: str, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env = {
        "PATH": SAFE_PATH,
        "HOME": cwd,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "TMPDIR": cwd,
    }
    if extra:
        env.update(extra)
    return env


def _make_preexec(limits: Dict[str, Optional[int]]):
    def _pre():  # runs in the child between fork and exec
        import resource

        def _set(res, val):
            if val is None:
                return
            try:
                soft, hard = resource.getrlimit(res)
                if hard != resource.RLIM_INFINITY:
                    val = min(val, hard)
                resource.setrlimit(res, (val, val))
            except (ValueError, OSError):
                pass

        _set(resource.RLIMIT_CPU, limits.get("cpu_s"))
        _set(resource.RLIMIT_AS, limits.get("as_bytes"))
        _set(resource.RLIMIT_FSIZE, limits.get("fsize_bytes"))
        _set(resource.RLIMIT_NOFILE, limits.get("nofile"))
        _set(resource.RLIMIT_CORE, 0)
        if limits.get("nproc") is not None:
            _set(resource.RLIMIT_NPROC, limits.get("nproc"))

    return _pre


def _clip(text: str, max_output: int):
    if len(text) <= max_output:
        return text, False
    half = max_output // 2
    omitted = len(text) - 2 * half
    return text[:half] + "\n...[%d chars truncated]...\n" % omitted + text[-half:], True


def _killpg(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def run_scrubbed(
    argv: Sequence[str],
    cwd: str,
    timeout: float = 20,
    stdin: Optional[str] = None,
    limits: Optional[Dict[str, Optional[int]]] = None,
    env: Optional[Dict[str, str]] = None,
    max_output: int = AGENT_MAX_OUTPUT,
) -> ExecResult:
    """Run argv in its own session; SIGKILL the whole process group afterwards.

    Output goes to a temp file (not a pipe) so a background child holding the
    pipe open cannot stall us; stragglers are reaped by the group kill.
    `env` entries are ADDED to the minimal scrubbed env (never inherited).
    """
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update(limits)
    full_env = scrubbed_env(cwd, env)
    out_fd, out_path = tempfile.mkstemp(prefix="elw_out_")
    t0 = time.monotonic()
    timed_out = False
    try:
        with os.fdopen(out_fd, "w+b") as out_fh:
            proc = subprocess.Popen(
                list(argv),
                cwd=cwd,
                env=full_env,
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=out_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # setsid: new process group
                preexec_fn=_make_preexec(lim),
                close_fds=True,
            )
            pgid = proc.pid
            try:
                if stdin is not None:
                    try:
                        proc.stdin.write(stdin.encode("utf-8"))  # type: ignore[union-attr]
                        proc.stdin.close()  # type: ignore[union-attr]
                    except (BrokenPipeError, OSError):
                        pass
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                _killpg(pgid)
                proc.wait()
            finally:
                _killpg(pgid)  # reap background stragglers in the group
            out_fh.flush()
            out_fh.seek(0)
            raw = out_fh.read(max_output * 4 + 1)
        text = raw.decode("utf-8", errors="replace")
        text, truncated = _clip(text, max_output)
        code = proc.returncode if not timed_out else 124
        if timed_out:
            text += "\n[envlab] command timed out after %ss and was killed\n" % timeout
        return ExecResult(code, text, time.monotonic() - t0, timed_out, truncated)
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass


def new_workdir(prefix: str = "elw_") -> str:
    d = tempfile.mkdtemp(prefix=prefix)
    os.chmod(d, 0o700)
    return d


class LocalSandbox:
    """Soft isolation. See module docstring."""

    name = "local"

    def __init__(self, limits: Optional[Dict[str, Optional[int]]] = None):
        self.limits = limits

    def run(self, command: str, cwd: str, timeout: float) -> ExecResult:
        return run_scrubbed(["bash", "--noprofile", "--norc", "-c", command], cwd,
                            timeout=timeout, limits=self.limits, max_output=AGENT_MAX_OUTPUT)


class DockerSandbox:
    """One `docker run` per command. UNTESTED: no Docker daemon in the build env."""

    name = "docker"

    def __init__(self, image: str = "python:3.11-slim", memory: str = "1g",
                 cpus: str = "1", pids: int = 256):
        if shutil.which("docker") is None:
            raise RuntimeError("docker binary not found; use --backend local")
        self.image, self.memory, self.cpus, self.pids = image, memory, cpus, pids

    def argv(self, command: str, cwd: str) -> List[str]:
        return [
            "docker", "run", "--rm", "-i",
            "--network", "none",
            "--read-only",
            "--tmpfs", "/tmp:rw,size=64m",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", str(self.pids),
            "--memory", self.memory,
            "--cpus", self.cpus,
            "--user", "%d:%d" % (os.getuid(), os.getgid()),
            "-e", "HOME=/work", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-v", "%s:/work:rw" % os.path.abspath(cwd),  # only the task workdir
            "-w", "/work",
            self.image, "bash", "-c", command,
        ]

    def run(self, command: str, cwd: str, timeout: float) -> ExecResult:
        return run_scrubbed(self.argv(command, cwd), cwd, timeout=timeout + 10,
                            max_output=AGENT_MAX_OUTPUT)


def make_sandbox(backend: str = "local"):
    if backend == "local":
        return LocalSandbox()
    if backend == "docker":
        return DockerSandbox()
    raise ValueError("unknown backend %r" % backend)


def quote(s: str) -> str:
    return shlex.quote(s)
