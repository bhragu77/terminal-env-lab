# Recipe prefix is '>' (not TAB) so the file survives copy/paste and bootstrap.sh.
.RECIPEPREFIX = >
PY ?= python3
RUN_ID ?= qwen_v1
SEEDS ?= 5
ATTEMPTS ?= 8
WORKERS ?= 4

.PHONY: check test eval report failures judge export reference ui release clean

check:
> $(PY) -m envlab check --seeds 4

test:
> $(PY) -m pytest -q

eval:
> $(PY) -m envlab run --agent llm --seeds $(SEEDS) --attempts $(ATTEMPTS) --workers $(WORKERS) --run-id $(RUN_ID)

report:
> $(PY) -m envlab report --run-id $(RUN_ID)

failures:
> $(PY) -m envlab failures --run-id $(RUN_ID)

judge:
> $(PY) -m envlab judge --run-id $(RUN_ID) --judge rule

export:
> $(PY) -m envlab export --run-id $(RUN_ID)

reference:
> $(PY) -m envlab run --agent oracle --seeds 2 --attempts 2 --run-id ref_oracle
> $(PY) -m envlab run --agent noop --seeds 2 --attempts 2 --run-id ref_noop

ui:
> $(PY) -m envlab ui

release:
> $(PY) scripts/build_release.py

clean:
> find . -name __pycache__ -type d -prune -exec rm -rf {} +
