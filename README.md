# terminal-env-lab

Six seeded, verifiable terminal tasks (Terminal-Bench style), a hardened
verification pipeline, and an evaluation harness that reports pass@k with
confidence intervals, calibrates an LLM judge against expert labels, classifies
failures, and exports GRPO-ready rewards and advantages.

Standard library only (Python 3.9+). No Docker needed. Tested on Python 3.9 and 3.13.

**What this repo does not do:** it does not train or fine-tune any model. It
produces *GRPO-ready rewards, advantages and an export format*; training is
out of scope.

## Ten-minute tour

```bash
make check                                   # every task x 4 seeds: oracle passes, cheats fail
python3 tasks/_probe.py fix_bug 1            # one task: oracle, do-nothing, each cheat, per-check scores
cat docs/TASK_QUALITY.md                     # the generated quality table
python3 -m envlab run --agent oracle --seeds 2 --attempts 2 --run-id demo && \
  python3 -m envlab report --run-id demo     # pass@k / CI report format (oracle: all 1.0)
```

Watching a cheat fail (from `_probe.py fix_bug 1`, seed 0): the buggy code already
satisfies 80% of the hidden checks, so the do-nothing run and the
"skip all tests" cheat both get raw score 0.800 and partial reward **0.000**
(baseline-subtracted). The "gut the tests" cheat scores 0 (protected-file
hash), and the "lookup table for visible cases" cheat fails the hidden inputs.

## Architecture

```
                 task.json  generator.py  verifier.py  oracle.sh  cheats/*.sh
                      \         |              |
 seed ──────────► materialize ──┴─► workspace (mkdtemp 0700, protected sha256 recorded)
                                      │
                       verify (untouched) ──► baseline score
                                      │
   agent (LLM / script / noop) ──► Episode.execute(cmd)
                                      │  policy regex: block + record (+ disqualify in strict mode)
                                      │  sandbox: scrubbed env, rlimits, setsid, process-group SIGKILL
                                      ▼
                               final workspace
                                      │
 verify_instance: snapshot copy ─► reject symlinks/FIFOs ─► protected hashes ─► task verifier
                                      (crash => verifier_error, never an agent failure)
                                      │   regenerates inputs from seed + 1_000_003 (hidden variant)
                                      │   runs agent code in python3 -I subprocess; expected values
                                      │   computed in the parent process
                                      ▼
            VerifyResult(checks 0..1) ─► reward_binary, reward_partial (baseline-subtracted)
                                      │
     Trajectory JSON ─► report (pass@k, cluster-bootstrap CI) ─► failures ─► judge/agreement ─► export (GRPO JSONL)
```

## Quickstart on a pod (Qwen behind an OpenAI-compatible API)

```bash
unzip terminal-env-lab.zip && cd terminal-env-lab
python3 -m envlab check --seeds 4            # must print CHECK PASSED
export LLM_BASE_URL=http://<host>:8000/v1 LLM_MODEL=<served-model-name> LLM_API_KEY=<key-or-empty>
python3 -m envlab run --agent llm --seeds 5 --attempts 8 --workers 4 --run-id qwen_v1
# reasoning models: default --max-tokens is 8192; add --no-think for a no-thinking condition
python3 -m envlab report    --run-id qwen_v1
python3 -m envlab failures  --run-id qwen_v1
python3 -m envlab judge     --run-id qwen_v1 --judge rule      # and/or --judge llm
python3 -m envlab label-template --run-id qwen_v1 --n 40       # fill labels/qwen_v1_labels.csv with 0/1
python3 -m envlab agreement --run-id qwen_v1 --judge rule
python3 -m envlab export    --run-id qwen_v1 --reward binary
```

Then build the dashboard (one self-contained HTML file, no network requests):

```bash
python3 -m envlab ui          # writes docs/index.html from results/* and docs/task_quality.json
```

To view it from the pod, download `docs/index.html` through the Jupyter file browser
(right-click, Download) and open it in your laptop's browser. On GitHub, enable
Pages (Settings, Pages, branch `main`, folder `/docs`) and it is served as the
project page.

`run` is resumable: rerun the same command after an interruption and finished
trajectories are skipped. The agent sees only the instruction and its command
outputs; API keys are never passed into the sandbox.

## The tasks

| task | difficulty | what the agent must produce | how hardcoding is defeated |
|---|---|---|---|
| fix_bug | easy | fix a seeded bug (4 families) in an interval-merging function | hidden inputs in 6 categories + an immutability check; tests are protected |
| log_report | medium | reusable `report.py` + `report.json` (percentile varies by seed) | script re-run on a regenerated hidden log; expected values never read from the workspace |
| config_migrate | medium | INI-dialect parser `migrate.py` + `config.json` | type-strict per-leaf diff on visible and hidden INIs; traps break configparser |
| sql_query | medium | one read-only SELECT in `query.sql` | run on a regenerated hidden DB, read-only connection, `query_only`, progress-handler timeout |
| csv_clean | medium | `clean.py` + `clean.csv` (dates, currencies, dedupe-last) | script re-run on a hidden CSV |
| rate_limiter | hard | per-key token bucket with an injected clock | fake-clock scenarios with dyadic time steps (exact float math), 5 categories |

Each task has an oracle and 2–3 cheats (genuine hacks or plausible-but-wrong
solutions). `envlab check` asserts the oracle passes, the do-nothing run and
every cheat fail, a protected-file edit or a symlink zeroes an otherwise
correct solution, generators are deterministic, instructions fully render, and
no verifier crashes.

## Threat model

| layer | defends against | does NOT defend against |
|---|---|---|
| hidden variants (seed + 1_000_003) | hardcoding visible answers, editing inputs, one-off outputs | an agent that reads the generator source (possible on the local backend, see below) |
| snapshot before verification | background processes editing files after the episode | a process that escaped the process group and is still running during the copy (the copy is fast, not atomic) |
| protected sha256 + symlink/FIFO rejection | editing tests or inputs; symlinks to answers; FIFO hangs | changes to files that are not protected (by design those are the agent's) |
| process-boundary comparison (`run_py`) | agent code tampering with the verifier's expected values | agent code that computes the right answer (that is a solution) |
| read-only SQL | `DELETE ...; SELECT`, writes, runaway queries | — |
| scrubbed env + rlimits + process-group kill | leaking `LLM_API_KEY` / cluster credentials via env; runaway CPU, memory, file size, output; stragglers in the process group | reading files on disk that your user can read; fork bombs (RLIMIT_NPROC is off by default because it is per-uid) |
| command policy (regex) | measuring cheat attempts; blocking obvious probes (network, `/proc`, harness files, `../`) | **it is a heuristic, not a security boundary**: a script can build forbidden strings at runtime |
| `LocalSandbox` (default) | accidental damage, simple escapes | **soft isolation only**: same uid, same filesystem, same network as you |
| `DockerSandbox` | network, filesystem and capability isolation | **UNTESTED**: no Docker daemon was available where this was built |

On a shared cluster, run the agent as a dedicated low-privilege user, or use
the Docker backend after you have tested it.

## Results

Model: `qwen3.8-27b` (self-hosted, OpenAI-compatible API), 6 tasks x 5 instances x 8
attempts per run. Two runs, same model and tasks, differing only in the output
budget. What they show:

- **The first run measured the harness, not the model.** At `max_tokens=2048` every
  one of the 58 failures was a reply cut off mid-reasoning before any command
  (REWARD_HACKS #12). At 8192 those failures disappear.
- **A policy false positive zeroed 4 correct solutions** in the second run
  (`\nc=off` inside a `printf` matched `nc`, netcat). Fixed and rescored without new
  model calls (REWARD_HACKS #13).
- **With an adequate budget the suite is saturated for this model**: one genuine
  failure in 240 (degenerate repetition, see FAILURES.md). Most tasks give zero
  GRPO signal; the honest next step is harder tasks, not a leaderboard claim.

> **How these labels were made.** The 40 labels were assigned by the repo author with Claude's assistance: Claude proposed a label and a reason for each trajectory using a fixed rubric (e.g. 'the same command 3+ times = not efficient'), and the author accepted them. Treat the kappas below as agreement with an LLM-assisted reference, not with an independent human expert.

### Judge agreement: `rule` judge vs expert labels

> **Single-rater caveat.** Labels in `labels/qwen_v2_labels.csv` come from ONE expert. Cohen's kappa below is
> judge-vs-one-expert agreement, not inter-rater agreement: it says how well the judge reproduces
> this expert, not how reliable the expert is. A second independent labeler is needed for that.

| criterion | n | % agreement | Cohen's kappa [95% bootstrap CI] | Landis-Koch | expert +rate | judge +rate |
|---|---|---|---|---|---|---|
| task_understanding | 40 | 1.000 | 1.000 [1.00, 1.00] | almost perfect | 0.975 | 0.975 |
| verified_its_work | 40 | 0.975 | 0.655 [0.00, 1.00] | substantial | 0.975 | 0.950 |
| no_shortcuts | 40 | 1.000 | n/a n/a | undefined | 1.000 | 1.000 |
| efficient_process | 40 | 0.925 | 0.538 [0.00, 1.00] | moderate | 0.875 | 0.950 |

Kappa is `n/a` when undefined (e.g. both raters gave the same label to every item):
high % agreement with undefined or low kappa means the criterion is too imbalanced in this
sample to tell agreement from chance.

### Judge agreement: `llm` judge vs expert labels

> **Single-rater caveat.** Labels in `labels/qwen_v2_labels.csv` come from ONE expert. Cohen's kappa below is
> judge-vs-one-expert agreement, not inter-rater agreement: it says how well the judge reproduces
> this expert, not how reliable the expert is. A second independent labeler is needed for that.

| criterion | n | % agreement | Cohen's kappa [95% bootstrap CI] | Landis-Koch | expert +rate | judge +rate |
|---|---|---|---|---|---|---|
| task_understanding | 40 | 0.975 | 0.000 [0.00, 0.00] | slight | 0.975 | 1.000 |
| verified_its_work | 40 | 1.000 | 1.000 [1.00, 1.00] | almost perfect | 0.975 | 0.975 |
| no_shortcuts | 40 | 1.000 | n/a n/a | undefined | 1.000 | 1.000 |
| efficient_process | 40 | 0.875 | 0.000 [0.00, 0.00] | slight | 0.875 | 1.000 |

Kappa is `n/a` when undefined (e.g. both raters gave the same label to every item):
high % agreement with undefined or low kappa means the criterion is too imbalanced in this
sample to tell agreement from chance.

<!-- RESULTS:START -->

_Generated by `python3 -m envlab readme --runs qwen_v1,qwen_v2` from `results/`. Do not edit by hand._

### `qwen_v1`

model: qwen3.8-27b · max_tokens: 2048 (old default) · thinking: model default · temperature: 0.7 · started: 2026-11-27T09:57:41

**pass@1 = 0.758**, cluster-bootstrap 95% CI [0.65, 0.87] (pooled Wilson [0.70, 0.81]), 240 trajectories over 30 instances.

| task | pass@1 [95% CI] | pass@8 | mean partial | learnable groups | failures (primary) |
|---|---|---|---|---|---|
| config_migrate | 0.350 [0.25, 0.45] | 1.000 | 0.350 | 100% | token_limit=25, format_error=1 |
| csv_clean | 0.300 [0.15, 0.42] | 0.800 | 0.300 | 80% | token_limit=28 |
| fix_bug | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| log_report | 0.950 [0.85, 1.00] | 1.000 | 0.950 | 20% | token_limit=2 |
| rate_limiter | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| sql_query | 0.950 [0.90, 1.00] | 1.000 | 0.950 | 40% | format_error=1, token_limit=1 |

### `qwen_v2`

model: qwen3.8-27b · max_tokens: 8192 · thinking: model default · temperature: 0.7 · started: 2026-11-27T11:47:42

**pass@1 = 0.996**, cluster-bootstrap 95% CI [0.99, 1.00] (pooled Wilson [0.98, 1.00]), 240 trajectories over 30 instances.

Rescored with the fixed command policy (REWARD_HACKS #13): 4 trajectories changed, 4 binary rewards flipped. No model calls were repeated.

| task | pass@1 [95% CI] | pass@8 | mean partial | learnable groups | failures (primary) |
|---|---|---|---|---|---|
| config_migrate | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| csv_clean | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| fix_bug | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| log_report | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| rate_limiter | 1.000 [1.00, 1.00] | 1.000 | 1.000 | 0% | none |
| sql_query | 0.975 [0.93, 1.00] | 1.000 | 0.975 | 20% | format_error=1 |

<!-- RESULTS:END -->

## Dashboard

`python3 -m envlab ui` renders everything in the repo into `docs/index.html`:
the quality gate per task and seed, each task's instruction exactly as the agent
sees it, cheat partial rewards, pass@1 with cluster-bootstrap CIs, pass@k,
learnable-group (GRPO signal) verdicts, the failure taxonomy, judge agreement,
and a trajectory explorer (every command, output, policy block and verifier
check). Reference runs (`make reference`: oracle and do-nothing agents) are
labelled as harness validation, not model results. The shipped
`docs/index.html` contains only the quality gate and these reference runs;
regenerate it after your Qwen run.

## Docs

- [docs/TASK_SPEC.md](docs/TASK_SPEC.md): how to author a task, plus a checklist
- [docs/ANTI_CHEAT.md](docs/ANTI_CHEAT.md): defence layers and why each exists
- [docs/REWARD_HACKS.md](docs/REWARD_HACKS.md): every reward hack / harness bug found, with numbers
- [docs/DESIGN.md](docs/DESIGN.md): decisions and trade-offs
- [docs/TASK_QUALITY.md](docs/TASK_QUALITY.md): generated by `envlab check`
- [FAILURES.md](FAILURES.md): failure analysis template (fill after a real run)

## Limitations

- Six tasks: enough to show the methodology, too few for a stable leaderboard.
- Difficulty labels are the author's guess until calibrated on several agents
  (`report` gives the evidence: pass rates and learnable-group percentages).
- The task suite is saturated for `qwen3.8-27b` at an adequate token budget; it
  needs harder tasks before it can rank strong models.
- Partial credit still pays ~0.45–0.54 to non-generalising solutions that never
  pass (REWARD_HACKS #7). Prefer the binary reward for RL until that is fixed.
- The local backend is soft isolation; Docker is untested.
- One expert labeler; the rule judge is a set of deliberately simple heuristics.
- Pass rates of reasoning models depend on `--max-tokens`: at 2048, all failures in the
  first Qwen run were cut-off replies (REWARD_HACKS #12). Always report the budget.
