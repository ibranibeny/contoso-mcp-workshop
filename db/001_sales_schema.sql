-- Contoso sales sample data for the workshop. All names are fictitious.
-- Run as the database owner:  psql -d salesdb -v ON_ERROR_STOP=1 -f db/001_sales_schema.sql
-- Re-running it recreates the sample data (and drops the mcp views; db/002_mcp_reader.sql recreates them).
BEGIN;
DROP SCHEMA IF EXISTS mcp CASCADE;
DROP SCHEMA IF EXISTS sales CASCADE;
CREATE SCHEMA sales;

CREATE TABLE sales.products (
  id        int PRIMARY KEY,
  name      text NOT NULL,
  category  text NOT NULL,
  price_idr numeric(12, 2) NOT NULL
);
INSERT INTO sales.products VALUES
  (1, 'Kopi Susu Gula Aren', 'Beverages', 28000),
  (2, 'Es Teh Melati', 'Beverages', 15000),
  (3, 'Matcha Latte', 'Beverages', 35000),
  (4, 'Air Mineral 600 ml', 'Beverages', 6000),
  (5, 'Roti Bakar Cokelat', 'Bakery', 22000),
  (6, 'Croissant Butter', 'Bakery', 27000),
  (7, 'Keripik Singkong Balado', 'Snacks', 12000),
  (8, 'Kacang Mete Madu', 'Snacks', 30000);

CREATE TABLE sales.stores (
  id   int PRIMARY KEY,
  city text NOT NULL
);
INSERT INTO sales.stores VALUES (1, 'Jakarta'), (2, 'Surabaya'), (3, 'Bandung'), (4, 'Medan'), (5, 'Makassar');

CREATE TABLE sales.sales (
  id             bigserial PRIMARY KEY,
  sold_at        timestamptz NOT NULL,
  product_id     int NOT NULL REFERENCES sales.products (id),
  store_id       int NOT NULL REFERENCES sales.stores (id),
  qty            int NOT NULL,
  net_amount_idr numeric(14, 2) NOT NULL
);
-- One sale line per day, product and store from 1 Jan 2025 to 30 Nov 2026. Deterministic, so answers are reproducible.
INSERT INTO sales.sales (sold_at, product_id, store_id, qty, net_amount_idr)
SELECT (g.d + interval '10 hours') AT TIME ZONE 'Asia/Jakarta', p.id, s.id, q.qty, q.qty * p.price_idr
FROM generate_series(timestamp '2025-01-01', timestamp '2026-11-30', interval '1 day') AS g(d)
CROSS JOIN sales.products AS p
CROSS JOIN sales.stores AS s
CROSS JOIN LATERAL (
  SELECT 1 + ((extract(doy FROM g.d)::int * 7 + p.id * 13 + s.id * 17 + extract(year FROM g.d)::int) % 9)
           + CASE WHEN s.city = 'Jakarta' THEN 3 ELSE 0 END AS qty
) AS q;

CREATE TABLE sales.orders (
  order_id   text PRIMARY KEY,
  order_date date NOT NULL,
  store_id   int NOT NULL REFERENCES sales.stores (id),
  channel    text NOT NULL CHECK (channel IN ('Online', 'Store')),
  total_idr  numeric(14, 2) NOT NULL
);
INSERT INTO sales.orders (order_id, order_date, store_id, channel, total_idr)
SELECT format('SO-%s-%s-%s', to_char(g.d, 'YYYYMMDD'), s.id, c.channel), g.d::date, s.id, c.channel,
       50000 + ((extract(doy FROM g.d)::int * 31 + s.id * 101 + c.k * 977) % 400) * 1000
FROM generate_series(timestamp '2025-01-01', timestamp '2026-11-30', interval '1 day') AS g(d)
CROSS JOIN sales.stores AS s
CROSS JOIN (VALUES ('Online', 1), ('Store', 2)) AS c(channel, k);

-- Personal data that the MCP server must never reach: it isn't in any mcp view and mcp_reader has no grant on it.
CREATE TABLE sales.customers (
  id    int PRIMARY KEY,
  name  text NOT NULL,
  phone text NOT NULL,
  city  text NOT NULL
);
INSERT INTO sales.customers
SELECT i, format('Customer %s', i), format('+62 800-0000-%s', lpad(i::text, 4, '0')),
       (ARRAY['Jakarta', 'Surabaya', 'Bandung', 'Medan', 'Makassar'])[1 + i % 5]
FROM generate_series(1, 50) AS i;
COMMIT;
