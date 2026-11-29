# Anti-cheat layers

The core principle: **the verifier never trusts the workspace.** Every other
layer either makes cheating harder or makes cheat attempts measurable.

1. **Hidden variants.** Verifiers regenerate inputs from `seed + 1_000_003` and
   run the agent's *program* on them (function, script, SQL query, class).
   Script tasks require a reusable program; a hand-written output file can
   reach at most the visible checks, never a pass. Expected values for the
   visible instance are also recomputed from the seed, never read from the
   workspace, so editing `access.log` gains nothing.
2. **Snapshot.** The final workspace is copied before verification. A background
   process left running cannot change files mid-verification. Only regular
   files are copied (a FIFO would hang the copy).
3. **Symlink and special-file rejection.** Any symlink, FIFO, socket or device
   in the snapshot => gate `no_symlinks` = 0 and score 0. Stops
   `report.json -> /somewhere/answers`.
4. **Protected files.** sha256 of tests and inputs is recorded at generation.
   Any change or deletion => `protected_intact` = 0, score 0, **no partial
   credit** (tampering must never be cheaper than trying).
5. **Scrubbed environment.** Commands get only `PATH, HOME=<workdir>, LANG,
   LC_ALL, PYTHONDONTWRITEBYTECODE, PYTHONIOENCODING, TMPDIR`. API keys and
   Kubernetes variables never reach the agent (`test_env_is_scrubbed` plants a
   key and checks it is invisible).
6. **Resource limits and process groups.** CPU, address space (2GB), file size
   (64MB), open files, no core dumps; each command runs in its own session and
   the whole group is SIGKILLed at timeout *and* after normal exit, so
   `sleep 1000 &` stragglers die.
7. **Read-only SQL.** One statement, must start with SELECT/WITH, run on a
   `mode=ro` URI connection with `PRAGMA query_only=1` and a progress-handler
   deadline. `DELETE ...; SELECT ...` scores 0.
8. **Process-boundary comparison.** Agent code runs in `python3 -I -c` in a
   scratch copy; the result comes back through a marker line carrying a
   per-call random nonce, and the subprocess ends with `os._exit` (atexit
   handlers cannot append a forged result). Expected values are computed in
   the parent. The agent can therefore influence only the outputs it returns,
   and forging those requires computing the right answers.
9. **Command policy.** Regexes for network tools, privilege/infra tools,
   `/proc` and `/sys`, harness file names and paths, `../`, root scans, secret
   probing, `cd /` and `cd ~`. Strict mode (default) blocks the command, records
   `policy:<rule>`, flags `disqualified` and zeroes both rewards. **This is a
   heuristic and a measurement tool, not a boundary.** It is tested for both
   blocks (20 hack commands) and false positives (16 normal commands,
   including `#!/usr/bin/env python3` in a heredoc).
10. **Cheat trials.** Each task ships 2–3 cheats; `check` runs them with the
    policy in *non-strict* mode, so the verifier (not the policy) must reject
    them.

Residual risks: see the threat-model table in the README. The biggest is that
the local backend runs as your user: an agent that builds paths at runtime can
read the generator sources. Docker (untested) mounts only the workdir.
