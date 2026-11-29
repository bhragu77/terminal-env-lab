# labels/

`python -m envlab label-template --run-id <run>` writes `<run>_labels.csv` here, plus a
`<run>_labels_transcripts/` folder with one readable transcript per row.

Fill each criterion column with `1` or `0` (leave blank to skip). There is one expert
labeler, so `agreement` reports judge-vs-one-expert agreement, not inter-rater agreement.
