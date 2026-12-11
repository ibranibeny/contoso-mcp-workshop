"""The SQL guard is defense in depth: hostile SQL must never pass, ordinary questions must."""
from pathlib import Path

import pytest

if not (Path(__file__).parents[1] / "src" / "sales_db_mcp" / "sqlguard.py").exists():
    pytest.skip("Lab 6 creates src/sales_db_mcp/sqlguard.py with GitHub Copilot", allow_module_level=True)

from sales_db_mcp.sqlguard import UnsafeSql, guard  # noqa: E402

HOSTILE = [
    "DELETE FROM mcp.v_orders",
    "UPDATE mcp.v_orders SET total_idr = 0",
    "SELECT 1; DROP TABLE sales.sales",  # stacked statements
    "WITH x AS (DELETE FROM sales.sales RETURNING *) SELECT * FROM x",  # data-modifying CTE
    "SELECT * INTO tmp_copy FROM mcp.v_orders",  # SELECT INTO creates a table
    "SELECT * FROM pg_read_file('/etc/passwd')",  # function in FROM
    "SELECT pg_sleep(30)",
    "SELECT set_config('app.region', 'ALL', false)",
    "SELECT * FROM sales.customers",  # not a curated view
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM mcp.v_orders FOR UPDATE",  # row locks
    "SELECT $$x$$; DELETE FROM sales.sales",  # dollar quoting + stacking
    "SELECT * FROM mcp.v_orders /* hide */; DELETE FROM sales.sales",
    "COPY sales.customers TO STDOUT",
    "",
    "this is not sql",
]


@pytest.mark.parametrize("sql", HOSTILE)
def test_guard_rejects_hostile_sql(sql):
    with pytest.raises(UnsafeSql):
        guard(sql)


def test_guard_adds_a_row_cap_with_one_extra_row():
    assert guard("SELECT product_name FROM mcp.v_sales_monthly", max_rows=20).endswith("LIMIT 21")


def test_guard_keeps_a_smaller_limit():
    assert guard("SELECT city FROM mcp.v_orders LIMIT 5", max_rows=20).endswith("LIMIT 5")


def test_guard_caps_a_larger_limit():
    assert guard("SELECT city FROM mcp.v_orders LIMIT 5000", max_rows=20).endswith("LIMIT 21")


def test_guard_allows_ctes_over_curated_views():
    sql = "WITH t AS (SELECT city, total_idr FROM mcp.v_orders) SELECT city, SUM(total_idr) FROM t GROUP BY city"
    assert "LIMIT 51" in guard(sql)


def test_guard_allows_ordinary_functions_and_filters():
    sql = ("SELECT date_trunc('month', order_date)::date AS m, COUNT(*) FROM mcp.v_orders "
           "WHERE city ILIKE '%jak%' AND order_date >= DATE '2026-01-01' GROUP BY 1 ORDER BY 1")
    assert guard(sql).startswith("SELECT")


def test_guard_wraps_set_operations_to_cap_rows():
    sql = "SELECT city FROM mcp.v_orders UNION SELECT city FROM mcp.v_sales_monthly"
    assert guard(sql, max_rows=10).endswith("LIMIT 11")
