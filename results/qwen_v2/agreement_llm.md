# Judge agreement: `llm` judge vs expert labels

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
