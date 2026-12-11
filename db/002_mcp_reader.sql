-- Curated read-only surface and the least-privilege role used by sales-db-mcp. Run as the database owner:
--   PG_READER_PASSWORD='...' psql -d salesdb -v ON_ERROR_STOP=1 -f db/002_mcp_reader.sql
-- The password comes from the environment (psql 15+ \getenv), so it never appears on a command line.
\getenv reader_pw PG_READER_PASSWORD

BEGIN;
CREATE SCHEMA IF NOT EXISTS mcp;

CREATE OR REPLACE VIEW mcp.v_sales_monthly WITH (security_barrier = true) AS
SELECT date_trunc('month', s.sold_at AT TIME ZONE 'Asia/Jakarta')::date AS month,
       p.name AS product_name, p.category, st.city,
       SUM(s.net_amount_idr) AS revenue_idr, SUM(s.qty) AS units
FROM sales.sales AS s
JOIN sales.products AS p ON p.id = s.product_id
JOIN sales.stores AS st ON st.id = s.store_id
GROUP BY 1, 2, 3, 4;

CREATE OR REPLACE VIEW mcp.v_orders WITH (security_barrier = true) AS
SELECT o.order_id, o.order_date, st.city, o.channel, o.total_idr
FROM sales.orders AS o
JOIN sales.stores AS st ON st.id = o.store_id
WHERE o.order_date >= DATE '2025-01-01';

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mcp_reader') THEN
    CREATE ROLE mcp_reader LOGIN;
  END IF;
END
$$;
ALTER ROLE mcp_reader WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS CONNECTION LIMIT 20
  PASSWORD :'reader_pw';

-- Grants: CONNECT on this database, USAGE on schema mcp, SELECT on its views. Nothing on schema sales.
REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"DBNAME" TO mcp_reader;
REVOKE ALL ON SCHEMA sales FROM PUBLIC;
GRANT USAGE ON SCHEMA mcp TO mcp_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA mcp TO mcp_reader;

-- Useful defaults, NOT a security boundary (a session can override them): read-only, short statements, schema mcp.
ALTER ROLE mcp_reader SET default_transaction_read_only = on;
ALTER ROLE mcp_reader SET statement_timeout = '5s';
ALTER ROLE mcp_reader SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE mcp_reader SET search_path = mcp;
COMMIT;
