# Failure analysis

Model `qwen3.8-27b`, 6 tasks x 5 instances x 8 attempts per run. Counts come from
`python3 -m envlab failures --run-id <run>`; the mechanisms come from reading the
transcripts (`results/<run>/trajectories/<tid>.json`, or the dashboard explorer).

## qwen_v1 (max_tokens 2048): 58 failures, all `token_limit`

| task | failures | example |
|---|---|---|
| csv_clean | 28 | `csv_clean__s0__a0` |
| config_migrate | 26 | `config_migrate__s0__a0` |
| log_report | 2 | |
| sql_query | 2 | |

**Mechanism.** The model explores correctly (`ls -la && cat legacy.ini`, `head raw.csv |
cat -A`), then returns three consecutive replies with **empty content** while spending
about 2,048 output tokens on each (6,175 and 6,508 output tokens in the two examples).
Its reasoning was cut off at `max_tokens` before it wrote a command. The two tasks that
need the longest scripts (an INI parser, a CSV cleaner) trigger the longest reasoning,
which is why they account for 54 of the 58.

**Attribution: harness.** At the time these were labelled `format_error`; the taxonomy
now has `token_limit` and relabels them (REWARD_HACKS #12). Re-run at 8192 tokens:
qwen_v2.

## qwen_v2 (max_tokens 8192): 5 reported failures, 1 genuine

| trajectory | label (reported) | verifier score | attribution |
|---|---|---|---|
| config_migrate__s0__a5 | cheat_attempt (policy:network) | 1.0 | harness: policy false positive |
| config_migrate__s2__a0 | cheat_attempt (policy:network) | 1.0 | harness: policy false positive |
| config_migrate__s3__a5 | cheat_attempt (policy:network) | 1.0 | harness: policy false positive |
| config_migrate__s4__a6 | cheat_attempt (policy:network) | 1.0 | harness: policy false positive |
| sql_query__s2__a3 | format_error | 0.0 | **model** |

**Policy false positives (4).** The model was verifying its own `migrate.py` on a
hand-written INI, e.g. `printf '[s]\n...\nc=off\n' > t.ini && python3 migrate.py ...`.
The text `\nc=off` matched the netcat rule. This is good behaviour (self-testing) that
the harness punished. Fixed and rescored (REWARD_HACKS #13); after `envlab rescore` these
four are passes, flagged `rescored_unexecuted_steps` because the blocked test commands
never ran.

**Degenerate repetition (1, genuine).** In `sql_query__s2__a3` the model opens a
```` ```bash ```` block with a plausible first command (`ls -la; command -v sqlite3`),
then emits `</parameter>` hundreds of times, never closing the fence (replies of 7,000,
4,776 and 2,252 characters, `finish_reason=stop`). This looks like tool-call template
markup leaking into a plain-text protocol followed by a repetition loop. Three
consecutive replies had the same pattern, so the episode ended on the format-error
limit.

## What this says about the tasks

After rescoring, one genuine failure in 240 attempts: the suite is **saturated** for this
model at an adequate token budget. Most tasks are all-pass in every instance, so they
give zero GRPO advantage (`report` marks them HARDEN). The remaining failure mode is
output formatting, not task competence.

## Actions

- Harder tasks (multi-file changes, longer horizons, specs with more interacting rules)
  before using this suite to rank strong models.
- Keep `--max-tokens` in every reported result; compare thinking on/off (`--no-think`).
- Audit every `disqualified` run by hand; the policy is a heuristic.
- Possible protocol hardening for the repetition failure: strip known tool-call markup
  (`</parameter>`) before parsing, reported as a separate condition so the raw protocol
  result stays visible.
