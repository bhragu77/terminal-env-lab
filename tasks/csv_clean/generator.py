"""csv_clean generator: a messy CSV export + the reference cleaner."""
import csv
import datetime
import io
import os
import re
import sys
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng, write_file  # noqa: E402

SALT = "csv_clean"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CATS = ["Office Supplies", "Travel", "Food, Drinks", "Software", "Hardware", "Misc"]
SYMBOLS = ["$", "₹", "€"]

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DMY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_MON = re.compile(r"^([A-Z][a-z]{2}) (\d{1,2}), (\d{4})$")
_NUM = re.compile(r"^-?\d+(\.\d+)?$")


def parse_date(s):
    s = s.strip()
    try:
        m = _ISO.match(s)
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = _DMY.match(s)
        if m:
            return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        m = _MON.match(s)
        if m and m.group(1) in MONTHS:
            return datetime.date(int(m.group(3)), MONTHS.index(m.group(1)) + 1, int(m.group(2))).isoformat()
    except ValueError:
        return None
    return None


def parse_amount(s):
    t = s
    for sym in SYMBOLS:
        t = t.replace(sym, "")
    t = t.replace(",", "").replace(" ", "").strip()
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    if not _NUM.match(t):
        return None
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    if neg:
        d = -d
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def clean_rows(text):
    rows = {}
    reader = csv.reader(io.StringIO(text))
    first = True
    for rec in reader:
        if first:
            first = False
            continue
        if not rec or all(not f.strip() for f in rec) or len(rec) < 4:
            continue
        sid = rec[0].strip()
        if not sid.isdigit() or not sid.isascii():
            continue
        date = parse_date(rec[1])
        amount = parse_amount(rec[2])
        if date is None or amount is None:
            continue
        cat = " ".join(rec[3].split()).lower()
        rid = int(sid)
        rows.pop(rid, None)
        rows[rid] = [str(rid), date, amount, cat]
    return [rows[k] for k in sorted(rows)]


def _fmt_date(r, d):
    style = r.randrange(3)
    if style == 0:
        return d.isoformat()
    if style == 1:
        return "%02d/%02d/%d" % (d.day, d.month, d.year) if r.random() < 0.5 else "%d/%d/%d" % (d.day, d.month, d.year)
    return "%s %d, %d" % (MONTHS[d.month - 1], d.day, d.year)


def _fmt_amount(r, cents):
    neg = cents < 0
    v = abs(cents)
    whole, frac = divmod(v, 100)
    body = "{:,}".format(whole) if r.random() < 0.5 else str(whole)
    body += r.choice([".%02d" % frac, ".%02d" % frac, ".%d" % (frac // 10) if frac % 10 == 0 else ".%02d" % frac])
    sym = r.choice(["", ""] + SYMBOLS)
    if r.random() < 0.2:
        body = body.replace(",", ", ") if "," in body else " " + body
    if neg:
        return r.choice(["(%s%s)" % (sym, body), "-%s%s" % (sym, body)])
    return sym + body


def make_csv(seed):
    r = rng(SALT, seed)
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["ID", "Date", "Amount", "Category", "Note"])
    n = r.randint(40, 70)
    ids = list(range(1, n + 1))
    base = datetime.date(2025, 1, 1)
    for i in range(n + r.randint(8, 15)):
        rid = r.choice(ids) if i >= n else ids[i]
        d = base + datetime.timedelta(days=r.randint(0, 600))
        cents = r.randint(-50000, 500000)
        if cents == 0:
            cents = 1
        sid = str(rid)
        roll = r.random()
        if roll < 0.1:
            sid = r.choice(["0" + sid, " %s " % sid, "00" + sid])
        date_s = _fmt_date(r, d)
        amt_s = _fmt_amount(r, cents)
        cat = r.choice(CATS)
        cat = r.choice([cat, "  " + cat.upper() + " ", cat.replace(" ", "   "), cat.lower()])
        note = r.choice(["", "ok", "paid, late", 'said "hi"', "multi\nline note", "n/a"])
        bad = r.random()
        if bad < 0.04:
            sid = r.choice(["abc", "", "-3", "4.5", "#"])
        elif bad < 0.08:
            date_s = r.choice(["31/02/2026", "2026-13-01", "Foo 3, 2026", "2026/01/05", "30/02/2025"])
        elif bad < 0.11:
            amt_s = r.choice(["N/A", "", "12..5", "$-", "1.2.3"])
        if r.random() < 0.04:
            out.write("\n")
        if r.random() < 0.03:
            w.writerow([sid, date_s])  # too few fields
            continue
        w.writerow([sid, date_s, amt_s, cat, note])
    return out.getvalue()


def to_csv(rows):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["id", "date", "amount", "category"])
    for row in rows:
        w.writerow(row)
    return out.getvalue()


def generate(seed, workdir):
    write_file(workdir, "raw.csv", make_csv(seed))
    return {"params": {}, "protected": ["raw.csv"]}
