CREATE EXTENSION pg_stat_statements;
CREATE ROLE app LOGIN PASSWORD 'disposable';
CREATE TABLE orders AS
SELECT id, id % 100 AS customer, id % 997 AS amount
FROM generate_series(1, 99000) id;
ANALYZE orders;
GRANT SELECT ON orders TO app;
CREATE TABLE checkout (order_id text PRIMARY KEY, payment_key uuid);
GRANT SELECT, INSERT ON checkout TO app;
