# Plausible-but-wrong: BETWEEN on dates (misses Dec-31 23:xx timestamps) and
# COUNT(*) (counts items, not orders: join fan-out).
cat > query.sql <<SQLEOF
SELECT c.name AS name, COUNT(*) AS orders, ROUND(SUM(oi.qty * oi.unit_price), 2) AS total
FROM customers c
JOIN orders o ON o.customer_id = c.id
JOIN order_items oi ON oi.order_id = o.id
WHERE o.status <> 'cancelled'
  AND o.created_at BETWEEN '${ENVLAB_YEAR}-01-01' AND '${ENVLAB_YEAR}-12-31'
GROUP BY c.id
HAVING COUNT(*) >= ${ENVLAB_MIN_ORDERS}
ORDER BY total DESC, name ASC, c.id ASC;
SQLEOF
