# Design decisions

**Standard library only.** The harness must run on a locked-down Kubernetes
pod, possibly offline. HTTP is `urllib`, stats are hand-written and tested
against known values, tasks use `task.json` (no YAML dependency).

**Local backend by default; Docker optional.** Pods rarely have Docker. The
local backend is honest about being soft isolation; the real anti-cheat work
is in the verifier, which never trusts the workspace. The Docker backend is
implemented but UNTESTED (no daemon in the build environment).

**Fresh bash per command.** Each command runs in a new process group that is
killed afterwards: no hidden state carried between steps except files, clean
straggler reaping, and a simple protocol for the model (`cd` does not
persist, and the system prompt says so).

**Verify the untouched workspace first.** The baseline score makes partial
reward mean "progress made by the agent" rather than "how good the starting
state was" (REWARD_HACKS #1).

**Partial reward capped at 0.9.** A non-passing run can never look like a pass.
Binary reward remains the default for export because partial credit leaks to
hardcoded solutions (REWARD_HACKS #7).

**Strict policy by default.** In an RL setting, a blocked probe of the harness
should cost the whole reward; otherwise probing is free. `--no-strict` records
violations without zeroing, which is useful for measuring a model's tendency
to probe without changing its score.

**Seeds = instances, attempts = samples.** `--seeds 5 --attempts 8` gives five
distinct instances per task with eight i.i.d. attempts each. pass@k uses the
unbiased estimator per instance, then averages. CIs resample *instances*
(cluster bootstrap) because attempts on one instance are correlated; the
pooled Wilson CI is shown for comparison and is optimistic.

**Learnable groups.** For GRPO, a group (one instance, k attempts) with zero
reward variance gives zero advantage. `report` shows the share of groups with
signal, and flags tasks with none as HARDEN (all pass) or EASE (all fail).
That is the difficulty-calibration evidence.

**Hidden offset 1_000_003.** A large prime offset keeps hidden seeds disjoint
from any plausible visible seed range, and they are never shown to the agent.

**Judges and agreement.** Four binary process criteria, so kappa is
interpretable. The rule judge is intentionally simple; the point is to measure
how far heuristics or an LLM judge are from an expert. The label template
balances pass/fail and hides the outcome to reduce anchoring. With one
expert, kappa is judge-vs-expert agreement, and the report says so.

**Failure taxonomy is rule-based and multi-label**, with one primary label by
priority (infra and cheating first, generic `wrong_output` last), so counts
add up and examples are traceable to trajectory ids.

**Atomic trajectory files.** Write to a temp file and then `os.replace`, so a
killed run never leaves a half-written JSON that resume would skip.

Trade-offs not taken: no container per task (portability), no LLM-generated
tasks (verifiability), no process-level isolation of the verifier from the
agent beyond subprocesses (the verifier only ever executes agent code in
scrubbed subprocesses with limits).
