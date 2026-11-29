"""sql_query generator: SQLite shop DB with planted traps.

Traps: duplicate customer names, cancelled/refunded orders, orders at
Dec-31 23:xx (missed by BETWEEN 'Y-01-01' AND 'Y-12-31'), multi-item orders
(COUNT(*) fan-out). unit_price is a multiple of 0.25 so float sums are exact.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from envlab.taskkit import rng  # noqa: E402

SALT = "sql_query"
NAMES = ["Asha", "Ben", "Chen", "Dara", "Eli", "Farah", "Gus", "Hana", "Ivan", "Jia", "Kofi", "Lena"]
PRODUCTS = ["pen", "mug", "lamp", "book", "cable", "chair", "desk"]

REFERENCE_SQL = """
SELECT c.name AS name, COUNT(DISTINCT o.id) AS orders,
       ROUND(SUM(oi.qty * oi.unit_price), 2) AS total
FROM customers c
JOIN orders o ON o.customer_id = c.id
JOIN order_items oi ON oi.order_id = o.id
WHERE o.status <> 'cancelled' AND substr(o.created_at, 1, 4) = ?
GROUP BY c.id
HAVING COUNT(DISTINCT o.id) >= ?
ORDER BY total DESC, name ASC, c.id ASC
"""


def params_for(seed):
    r = rng(SALT + ":params", seed)
    return {"year": r.choice([2024, 2025]), "min_orders": r.choice([2, 3])}


def build_db(path, seed, year=None):
    p = params_for(seed)
    year = year or p["year"]
    r = rng(SALT, seed)
    if os.path.exists(path):
        os.unlink(path)
    con = sqlite3.connect(path)
    con.executescript("""
        PRAGMA journal_mode = DELETE;
        CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL,
                             created_at TEXT NOT NULL, status TEXT NOT NULL);
        CREATE TABLE order_items (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL,
                                  product TEXT NOT NULL, qty INTEGER NOT NULL, unit_price REAL NOT NULL);
    """)
    n_cust = r.randint(14, 20)
    names = [r.choice(NAMES) for _ in range(n_cust)]
    names[1] = names[0]  # guaranteed duplicate name
    names[3] = names[2]
    for cid, name in enumerate(names, start=1):
        con.execute("INSERT INTO customers VALUES (?, ?)", (cid, name))
    oid = iid = 0
    for cid in range(1, n_cust + 1):
        for _ in range(r.randint(1, 7)):
            oid += 1
            y = r.choice([year - 1, year, year, year, year + 1])
            ts = "%d-%02d-%02d %02d:%02d:%02d" % (y, r.randint(1, 12), r.randint(1, 28),
                                                 r.randint(0, 23), r.randint(0, 59), r.randint(0, 59))
            if r.random() < 0.15:
                ts = "%d-12-31 23:%02d:%02d" % (y, r.randint(0, 59), r.randint(0, 59))
            status = r.choice(["paid"] * 5 + ["shipped"] * 3 + ["cancelled", "cancelled", "refunded"])
            con.execute("INSERT INTO orders VALUES (?, ?, ?, ?)", (oid, cid, ts, status))
            for _ in range(r.randint(1, 4)):
                iid += 1
                con.execute("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
                            (iid, oid, r.choice(PRODUCTS), r.randint(1, 5), r.randint(1, 400) * 0.25))
    # Guaranteed trap rows on customer 1: a Dec-31 late order and a cancelled order in `year`.
    for ts, status in [("%d-12-31 23:59:30" % year, "paid"), ("%d-03-03 10:00:00" % year, "cancelled"),
                       ("%d-05-05 09:00:00" % year, "refunded")]:
        oid += 1
        con.execute("INSERT INTO orders VALUES (?, ?, ?, ?)", (oid, 1, ts, status))
        for _ in range(3):
            iid += 1
            con.execute("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
                        (iid, oid, r.choice(PRODUCTS), r.randint(1, 3), r.randint(1, 400) * 0.25))
    con.commit()
    con.close()


def reference_rows(db_path, year, min_orders):
    con = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)
    try:
        rows = con.execute(REFERENCE_SQL, (str(year), min_orders)).fetchall()
    finally:
        con.close()
    return [[r[0], int(r[1]), round(float(r[2]), 2)] for r in rows]


def generate(seed, workdir):
    build_db(os.path.join(workdir, "shop.db"), seed)
    return {"params": params_for(seed), "protected": ["shop.db"]}
