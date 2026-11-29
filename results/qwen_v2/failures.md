# Failure analysis: `qwen_v2`

240 trajectories, 1 failures. Rule-based taxonomy (see envlab/failures.py); each failure gets one *primary* label (first in priority order) and may carry several labels.

| category | primary | any label | meaning | example trajectories |
|---|---|---|---|---|
| format_error | 1 | 1 | stopped after repeated protocol violations (no valid bash block / DONE) | sql_query__s2__a3 |
| no_action | 0 | 1 | declared DONE (or stopped) without running any command |  |

## Per task (primary labels)

- **sql_query**: format_error=1

## Notes for FAILURES.md

Open 2-3 example trajectories per top category (results/<run>/trajectories/<tid>.json) and write
down the *mechanism* (what the agent misunderstood), not just the label.
