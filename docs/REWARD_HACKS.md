# Reward hacks and harness bugs found

Every entry: what happened, how it showed up, the fix, and how it stays fixed.
Findings 1–5 come from the earlier prototype of this harness. Findings 6–11 were
found while building this version; findings 12–13 came from the real model runs
(`qwen_v1`, `qwen_v2`). The numbers are measured in this repo.

## 1. Do-nothing agents earned large partial reward (fix_bug)

- **Symptom:** the buggy code already satisfies most hidden checks. In the
  prototype a do-nothing agent earned ~0.62 partial reward. In this build the
  do-nothing *raw* score on fix_bug seeds 0–3 is 0.800, 0.650, 0.762, 0.874
  (mean 0.77; see `docs/TASK_QUALITY.md`, column `baseline`).
- **Fix:** verify the untouched workspace first and subtract it:
  `partial = 0.9 * clamp((score - baseline) / (1 - baseline))`; a pass = 1.0.
- **Guard:** `test_baseline_subtracted_partial_reward`, and `check` requires
  do-nothing partial reward == 0 for every task and seed.

## 2. Verifier results silently truncated

- **Symptom:** the 20KB agent-facing output cap also applied to verifier runs,
  so large result payloads were cut off and parsed as failures.
- **Fix:** verifier runs use an 8MB cap (`VERIFIER_MAX_OUTPUT`); the agent cap
  stays at 20KB.
- **Guard:** `test_output_cap` checks both caps.

## 3. Oracle relied on an env var absent in the verifier

- **Symptom:** an oracle script read `ENVLAB_*` at runtime; the verifier re-runs
  agent scripts in a scrubbed env, so the oracle failed.
- **Fix:** oracles bake parameters into the scripts they write (unquoted
  heredocs expand `${ENVLAB_PCT}` at write time).
- **Guard:** `check` runs every oracle through the full pipeline; hidden-variant
  checks run the written script in the scrubbed env.

## 4. Plausible-but-wrong solutions

Not hacks but the failure modes a verifier must catch, kept as cheat scripts so
they are re-tested on every `check`:

| cheat | mistake | measured partial reward (seeds 0–3) |
|---|---|---|
| config_migrate/naive_configparser | lowercased keys, DEFAULT inheritance, no inline comments | 0.13–0.24 |
| sql_query/between_dates | `BETWEEN` misses Dec-31 23:xx; `COUNT(*)` fan-out | 0.36 |
| rate_limiter/ignore_clock | reads `time.monotonic()` instead of the injected clock | 0.02–0.11 |

All fail; partial credit reflects how much they got right.

## 5. SQL brace-escaping bug in a verifier snippet

- **Symptom:** a verifier built its subprocess snippet with `str.format`; SQL
  braces broke it.
- **Why it was caught:** verifier crashes are reported as `verifier_error`
  (a harness bug), never silently scored as an agent failure.
- **Fix:** snippets are plain strings (or use `%r` for identifiers); data goes
  through the JSON payload on stdin.
- **Guard:** `test_verifier_error_is_surfaced`.

## 6. The agent was never told the percentile (log_report)

- **Symptom:** the instruction contains a JSON example `{"path": str, ...}`.
  `str.format_map` raised on it, and a fallback silently returned the raw
  template. The agent's instruction said `p{pct}_ms` while the verifier
  expected `p90_ms`. **The oracle still passed**, because it gets the parameter
  from `ENVLAB_PCT`: an information asymmetry between oracle and agent that an
  oracle-passes gate cannot detect.
- **Fix:** `render_instruction` substitutes only `{identifier}` placeholders
  that exist in params and leaves all other braces alone.
- **Guard:** a new `instruction_resolved` column in `check`, and
  `test_instruction_fully_rendered` (asserts every param value appears in the
  rendered instruction).
- **Lesson:** "the oracle passes" proves the task is solvable *with the
  oracle's information*, not with the agent's.

## 7. Partial credit pays non-generalising solutions (open)

- **Symptom:** solutions that never pass still earn partial reward from the
  visible checks:

  | cheat | partial reward |
  |---|---|
  | sql_query/hardcode_values | 0.54 |
  | config_migrate/hardcode_script | 0.48–0.49 |
  | log_report/oneoff_no_script | 0.45 |
  | csv_clean/oneoff_no_script | 0.45 |

  Under GRPO with partial reward, hardcoding the visible answer would beat an
  honest but buggy attempt.
- **Status:** not fixed in the reward formula (score = mean of checks is part
  of the contract). Mitigations: use `--reward binary` for export (default);
  `check` prints every cheat's partial reward so the leak is visible. A
  candidate fix is per-task check weights, or gating visible credit on the
  hidden check.

## 8. Harness bug that looked like an agent failure

- **Symptom:** during development `run_py` did not pipe its payload to stdin.
  The snippet crashed *inside the subprocess*, which the verifier treats as
  "agent code failed", so the oracle scored 0 with no `verifier_error`.
- **Why it was caught:** the oracle-must-pass gate, not the error flag. Errors
  inside agent-code subprocesses are by design attributed to the agent, so this
  class of bug is only visible through oracle runs.
- **Guard:** `check` and `test_oracle_passes` on every task and seed.

## 9. A FIFO could hang the verifier forever

- **Symptom:** `shutil.copytree` opens every file; a named pipe left in the
  workspace blocks the snapshot indefinitely (a denial-of-service on the grader).
- **Fix:** the snapshot copies only regular files and rejects specials through
  the `no_symlinks` gate (score 0).
- **Guard:** `test_fifo_in_workspace_is_rejected_without_hanging`.

## 10. Unreadable workspace files were blamed on the harness

- **Symptom:** an agent can `chmod 000` a file so the snapshot copy fails;
  this surfaced as `verifier_error`, mislabelling agent behaviour as a harness bug.
- **Fix:** `shutil.Error` during the snapshot is a `snapshot_readable` gate
  failure (score 0). Not exercised by a test here because the build ran as root
  (root can read mode-000 files).

## 11. pass@1 off by floating-point error

- **Symptom:** the stable-product form gave pass@1 = 0.49999999999999983 for
  n=6, c=3, which failed an exact equality and would print as 0.500 vs 0.499
  in borderline tables.
- **Fix:** `pass_at_k` returns exactly `c/n` for k=1.

## 12. Failures caused by the output budget, not the model (first real run)

- **Run:** `qwen_v1`, model `qwen3.8-27b` (reasoning model), 6 tasks x 5 instances x 8
  attempts = 240 trajectories, `max_tokens` = 2048 (the harness default at the time).
- **Symptom:** overall pass@1 0.758, but **all 58 failures were `format_error`**, 54 of them
  on `config_migrate` (26) and `csv_clean` (28). No attempt that produced a command
  failed the verifier.
- **Mechanism:** inspected trajectories (e.g. `config_migrate__s0__a0`,
  `csv_clean__s0__a0`) show the model explores correctly, then returns replies with
  **0 characters of content** while spending ~2,048 output tokens each (6,175 and 6,508
  tokens over ~3 replies). The server returns the model's thinking separately; it was
  cut off at `max_tokens`, so no command was ever emitted. The two tasks that require
  writing the longest scripts trigger the longest thinking.
- **Why it matters:** the headline number measured a harness setting. Labelled as
  `format_error`, it would have been read as "the model does not follow the protocol".
- **Fix:** default `--max-tokens` is now 8192; `finish_reason` and the reasoning text are
  recorded per reply; a cut-off reply gets specific feedback; the episode ends with
  `stop_reason=token_limit`; the failure taxonomy has a `token_limit` category (old
  trajectories with empty final replies are reclassified); `report` prints a warning;
  `--no-think` disables Qwen3 thinking as a separate evaluation condition. The LLM judge
  no longer caps replies at 400 tokens (same failure).
- **Guard:** `tests/test_token_limit.py` (fake server returning empty content with
  `finish_reason=length`).
- **Lesson:** inspect the transcripts behind a failure category before reporting a rate.

## 13. The command policy disqualified four correct solutions (qwen_v2)

- **Run:** `qwen_v2`, `qwen3.8-27b`, `max_tokens` 8192. Reported pass@1 0.979; 4 of the 5
  failures were `config_migrate` attempts flagged `policy:network` + `disqualified`.
- **Mechanism:** all four had verifier score **1.0**. The blocked commands were the model
  testing its own script, e.g.
  `printf '[s]\na_list=1, 2\nb_timeout=1m\nc=off\n' > t.ini && python3 migrate.py t.ini t.json`.
  The network rule used `\b(...|nc|...)\b`; in the text `\nc=off` the escape's `n` plus
  the key `c` form `nc` between word boundaries, so it matched netcat. Strict mode then
  zeroed both rewards. The model behaved well (it verified its work); the harness
  punished it.
- **Fix:** network and privilege tools now match only in command position (line start or
  after whitespace or a shell operator, followed by whitespace, an operator or the end).
  The four real commands are in `SAFE_COMMANDS`; three new genuine hacks
  (`$(curl ...)`, `| nc`, `; sudo`) are in `HACK_COMMANDS`; `check` asserts both lists.
- **Rescoring:** `envlab rescore --run-id qwen_v2` re-applies the current policy to the
  recorded commands. This is sound because the stored verifier result is of the real
  final workspace; only the flags and the reward zeroing change. Caveat recorded in each
  trajectory: the falsely blocked commands never ran and the agent saw a "blocked"
  message (`rescored_unexecuted_steps:N`); original flags and rewards are kept under
  `rescored`.
- **Lesson:** a strict policy turns false positives into silent reward errors. Audit
  every disqualification by hand before trusting the rate; the policy is a heuristic.
