import os
import time

from envlab.sandbox import AGENT_MAX_OUTPUT, LocalSandbox, new_workdir, run_scrubbed


def _alive(pid):
    try:
        with open("/proc/%d/status" % pid) as fh:
            for line in fh:
                if line.startswith("State:"):
                    return "Z" not in line.split(":", 1)[1]
    except OSError:
        return False
    return True


def test_timeout_kills_process_group():
    wd = new_workdir()
    t0 = time.monotonic()
    res = run_scrubbed(["bash", "-c", "sleep 60 & echo $! > bg.pid; sleep 60"], wd, timeout=1)
    assert res.timed_out and res.exit_code == 124
    assert time.monotonic() - t0 < 10
    pid = int(open(os.path.join(wd, "bg.pid")).read())
    time.sleep(0.2)
    assert not _alive(pid)


def test_background_stragglers_reaped_after_normal_exit():
    wd = new_workdir()
    t0 = time.monotonic()
    res = run_scrubbed(["bash", "-c", "sleep 60 & echo $! > bg.pid; echo hi"], wd, timeout=10)
    assert res.exit_code == 0 and "hi" in res.output
    assert time.monotonic() - t0 < 5  # did not wait for the background sleep
    pid = int(open(os.path.join(wd, "bg.pid")).read())
    time.sleep(0.2)
    assert not _alive(pid)


def test_env_is_scrubbed(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-PLANTED-SECRET")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    wd = new_workdir()
    res = run_scrubbed(["bash", "-c", "env; echo key=$LLM_API_KEY"], wd, timeout=5)
    assert "sk-PLANTED-SECRET" not in res.output
    assert "KUBERNETES" not in res.output
    assert "HOME=%s" % wd in res.output


def test_output_cap():
    wd = new_workdir()
    res = LocalSandbox().run("python3 -c \"print('x' * 200000)\"", wd, 10)
    assert res.truncated
    assert len(res.output) < AGENT_MAX_OUTPUT + 200
    big = run_scrubbed(["python3", "-c", "print('y' * 200000)"], wd, timeout=10, max_output=8_000_000)
    assert not big.truncated and big.output.count("y") == 200000


def test_fsize_limit():
    wd = new_workdir()
    res = run_scrubbed(["bash", "-c", "head -c 100000000 /dev/zero > big.bin; echo done"], wd, timeout=10)
    assert os.path.getsize(os.path.join(wd, "big.bin")) <= 64 * 1024 ** 2
