# Failure analysis: `qwen_v1`

240 trajectories, 58 failures. Rule-based taxonomy (see envlab/failures.py); each failure gets one *primary* label (first in priority order) and may carry several labels.

| category | primary | any label | meaning | example trajectories |
|---|---|---|---|---|
| token_limit | 56 | 56 | replies hit max_tokens (or came back empty) before any command: usually the model's reasoning exhausted the output budget; a harness setting, not task skill | config_migrate__s0__a0, config_migrate__s0__a3, config_migrate__s0__a4 |
| format_error | 2 | 2 | stopped after repeated protocol violations (no valid bash block / DONE) | config_migrate__s3__a5, sql_query__s3__a1 |

## Per task (primary labels)

- **config_migrate**: token_limit=25, format_error=1
- **csv_clean**: token_limit=28
- **log_report**: token_limit=2
- **sql_query**: token_limit=1, format_error=1

## Notes for FAILURES.md

Open 2-3 example trajectories per top category (results/<run>/trajectories/<tid>.json) and write
down the *mechanism* (what the agent misunderstood), not just the label.
