# Reference solution: csv module + Decimal, invalid rows dropped before dedupe.
cat > clean.py <<'PYEOF'
#!/usr/bin/env python3
import csv
import datetime
import re
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
MON = re.compile(r"^([A-Z][a-z]{2}) (\d{1,2}), (\d{4})$")
NUM = re.compile(r"^-?\d+(\.\d+)?$")


def parse_date(s):
    s = s.strip()
    try:
        m = ISO.match(s)
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = DMY.match(s)
        if m:
            return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        m = MON.match(s)
        if m and m.group(1) in MONTHS:
            return datetime.date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2))).isoformat()
    except ValueError:
        return None
    return None


def parse_amount(s):
    t = s
    for sym in ("$", "₹", "€"):
        t = t.replace(sym, "")
    t = t.replace(",", "").replace(" ", "").strip()
    neg = t.startswith("(") and t.endswith(")")
    if neg:
        t = t[1:-1]
    if not NUM.match(t):
        return None
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    return str((-d if neg else d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def main(src, dst):
    rows = {}
    with open(src, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        for rec in reader:
            if not rec or all(not f.strip() for f in rec) or len(rec) < 4:
                continue
            sid = rec[0].strip()
            if not (sid.isascii() and sid.isdigit()):
                continue
            date, amount = parse_date(rec[1]), parse_amount(rec[2])
            if date is None or amount is None:
                continue
            rid = int(sid)
            rows.pop(rid, None)
            rows[rid] = [str(rid), date, amount, " ".join(rec[3].split()).lower()]
    with open(dst, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "date", "amount", "category"])
        for rid in sorted(rows):
            w.writerow(rows[rid])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
PYEOF
python3 clean.py raw.csv clean.csv
head -n 5 clean.csv
