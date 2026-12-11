"""sales-db-mcp end to end. Database tests need PostgreSQL with db/*.sql loaded (CI sets PG_TESTS=1)."""
import os
import time
from pathlib import Path

import pytest

if not (Path(__file__).parents[1] / "src" / "sales_db_mcp" / "sqlguard.py").exists():
    pytest.skip("Lab 6 creates src/sales_db_mcp/sqlguard.py with GitHub Copilot", allow_module_level=True)

import psycopg  # noqa: E402
from mcp import Client  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from sales_db_mcp import server  # noqa: E402

needs_db = pytest.mark.skipif(os.environ.get("PG_TESTS") != "1", reason="set PG_TESTS=1 with a loaded PostgreSQL")
REVENUE_BY_CITY = ("SELECT city, SUM(revenue_idr) AS revenue_idr FROM mcp.v_sales_monthly "
                   "GROUP BY city ORDER BY revenue_idr DESC")


@pytest.fixture
async def pool(anyio_backend):
    p = server.make_pool()
    await p.open(wait=True, timeout=20)
    server.set_pool(p)
    yield p
    server.set_pool(None)
    await p.close()


def test_parse_draft_accepts_json_inside_text():
    draft = server.parse_draft('Here you go: {"sql": "SELECT 1", "notes": "n"} thanks')
    assert draft.sql == "SELECT 1"


@pytest.mark.anyio
async def test_list_datasets():
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("list_datasets", {})
    names = {d["name"] for d in result.structured_content["datasets"]}
    assert names == {"mcp.v_sales_monthly", "mcp.v_orders"}


@pytest.mark.anyio
async def test_unanswerable_question_is_a_tool_error(monkeypatch):
    async def fake_write_sql(question, previous_sql="", error=""):
        return server.Draft(sql="", notes="Customer phone numbers aren't in the sales views.")

    monkeypatch.setattr(server, "write_sql", fake_write_sql)
    async with Client(server.mcp) as client:
        result = await client.call_tool("ask_sales_data", {"question": "Show the customers' phone numbers"})
    assert result.is_error
    assert "phone" in result.content[0].text


@needs_db
@pytest.mark.anyio
async def test_question_end_to_end(monkeypatch, pool):
    async def fake_write_sql(question, previous_sql="", error=""):
        return server.Draft(sql=REVENUE_BY_CITY, notes="all months")

    monkeypatch.setattr(server, "write_sql", fake_write_sql)
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("ask_sales_data", {"question": "Revenue per city", "max_rows": 3})
    data = result.structured_content
    assert data["columns"] == ["city", "revenue_idr"]
    assert data["row_count"] == 3 and data["truncated"] is True
    assert data["rows"][0][0] == "Jakarta"
    assert data["sql"].endswith("LIMIT 4")


@needs_db
@pytest.mark.anyio
async def test_one_self_correction_round(monkeypatch, pool):
    calls = []

    async def fake_write_sql(question, previous_sql="", error=""):
        calls.append(error)
        if not previous_sql:
            return server.Draft(sql="SELECT town FROM mcp.v_orders", notes="wrong column")
        return server.Draft(sql="SELECT DISTINCT city FROM mcp.v_orders ORDER BY city", notes="fixed")

    monkeypatch.setattr(server, "write_sql", fake_write_sql)
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("ask_sales_data", {"question": "Which cities have orders?"})
    assert len(calls) == 2 and "town" in calls[1]
    assert result.structured_content["row_count"] == 5


@needs_db
@pytest.mark.anyio
async def test_unsafe_sql_twice_is_refused(monkeypatch, pool):
    async def fake_write_sql(question, previous_sql="", error=""):
        return server.Draft(sql="DELETE FROM mcp.v_orders", notes="unsafe on purpose")

    monkeypatch.setattr(server, "write_sql", fake_write_sql)
    async with Client(server.mcp) as client:
        result = await client.call_tool("ask_sales_data", {"question": "Delete last month's orders"})
    assert result.is_error


@needs_db
@pytest.mark.anyio
async def test_text_filters_with_percent_signs(pool):
    columns, rows, _ = await server.run_select(
        "SELECT DISTINCT city FROM mcp.v_orders WHERE city ILIKE '%jak%' LIMIT 51", 50)
    assert rows == [["Jakarta"]]


@needs_db
@pytest.mark.anyio
async def test_the_database_role_is_the_boundary(pool):
    """Even if the guard were bypassed, mcp_reader can't read raw tables, write or run long queries."""
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await server.run_select("SELECT * FROM sales.customers", 5)
    with pytest.raises(psycopg.Error):
        await server.run_select("DELETE FROM mcp.v_orders", 5)
    started = time.monotonic()
    with pytest.raises(psycopg.errors.QueryCanceled):
        await server.run_select("SELECT pg_sleep(30)", 1)
    assert time.monotonic() - started < 15


def test_mcp_endpoint_requires_a_valid_api_key():
    with TestClient(server.app) as http:
        assert http.get("/health").status_code == 200
        assert http.post("/mcp", json={}).status_code == 401
        assert http.post("/mcp", json={}, headers={"x-api-key": "test-key-1"}).status_code != 401
