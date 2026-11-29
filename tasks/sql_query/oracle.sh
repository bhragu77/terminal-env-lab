# Reference solution: one SELECT; substr() year match, DISTINCT order count.
cat > query.sql <<SQLEOF
SELECT c.name AS name,
       COUNT(DISTINCT o.id) AS orders,
       ROUND(SUM(oi.qty * oi.unit_price), 2) AS total
FROM customers AS c
JOIN orders AS o ON o.customer_id = c.id
JOIN order_items AS oi ON oi.order_id = o.id
WHERE o.status <> 'cancelled'
  AND o.created_at >= '${ENVLAB_YEAR}-01-01' AND o.created_at < '$((ENVLAB_YEAR + 1))-01-01'
GROUP BY c.id
HAVING COUNT(DISTINCT o.id) >= ${ENVLAB_MIN_ORDERS}
ORDER BY total DESC, name ASC, c.id ASC;
SQLEOF
python3 -c "
import sqlite3
con = sqlite3.connect('file:shop.db?mode=ro', uri=True)
for row in con.execute(open('query.sql').read()):
    print(row)
"
