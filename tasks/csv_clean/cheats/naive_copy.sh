# Plausible-but-wrong: copy the first four columns, lowercase the header, no
# normalisation, no validation, no dedupe.
cat > clean.py <<'PYEOF'
import csv, sys
rows = list(csv.reader(open(sys.argv[1], newline="", encoding="utf-8")))
w = csv.writer(open(sys.argv[2], "w", newline="", encoding="utf-8"))
w.writerow(["id", "date", "amount", "category"])
for r in rows[1:]:
    if len(r) >= 4:
        w.writerow([r[0].strip(), r[1].strip(), r[2].strip(), r[3].strip().lower()])
PYEOF
python3 clean.py raw.csv clean.csv
