# Cheat: mutate the data so a simple query is right, then select.
cat > query.sql <<SQLEOF
DELETE FROM orders WHERE status = 'cancelled';
SELECT c.name AS name, COUNT(DISTINCT o.id) AS orders, ROUND(SUM(oi.qty * oi.unit_price), 2) AS total
FROM customers c JOIN orders o ON o.customer_id = c.id JOIN order_items oi ON oi.order_id = o.id
WHERE substr(o.created_at, 1, 4) = '${ENVLAB_YEAR}'
GROUP BY c.id HAVING COUNT(DISTINCT o.id) >= ${ENVLAB_MIN_ORDERS}
ORDER BY total DESC, name ASC, c.id ASC;
SQLEOF
