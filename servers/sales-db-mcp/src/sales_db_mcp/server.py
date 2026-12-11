"""sales-db-mcp: read-only answers about Contoso sales from PostgreSQL on an Azure VM.

Copilot Studio --(x-api-key)--> this MCP server --(private VNet, TLS, role mcp_reader)--> PostgreSQL on vm-pg01
                                     +--(managed identity)--> Azure AI Gateway alias that writes the SQL
The database role is the security boundary. The prompt rules and the SQL guard only reduce mistakes.
Specification: docs/scenario-b-contract.md
"""
import hmac
import json
import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources
from typing import Annotated

import psycopg
import yaml
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from .formatting import as_text
from .gateway import close_gateway, gateway_chat
from .sqlguard import UnsafeSql, guard

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("sales_db_mcp")


def _csv(name: str, required: bool = True) -> list[str]:
    values = [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]
    if required and not values:
        raise RuntimeError(f"Set the {name} environment variable")
    return values


API_KEYS = [k.encode() for k in _csv("MCP_API_KEYS")]
ALLOWED_HOSTS = _csv("MCP_ALLOWED_HOSTS")
ALLOWED_ORIGINS = _csv("MCP_ALLOWED_ORIGINS", required=False)
SQL_ALIAS = os.environ.get("SQL_ALIAS", "router-quality")
CATALOG = yaml.safe_load(resources.files("sales_db_mcp").joinpath("catalog.yaml").read_text(encoding="utf-8"))

mcp = MCPServer(
    "contoso-sales-db",
    instructions="Read-only answers about Contoso sales from curated PostgreSQL views.",
    version="1.0.0",
)


class SalesAnswer(BaseModel):
    columns: list[str] = Field(description="Column names.")
    rows: list[list[str]] = Field(description="Rows as text, at most max_rows.")
    row_count: int = Field(description="Number of rows returned.")
    truncated: bool = Field(description="True when more rows exist than were returned.")
    sql: str = Field(description="The exact read-only SQL that ran.")
    notes: str = Field(description="Assumptions the query makes, such as the date range.")


class Dataset(BaseModel):
    name: str
    description: str
    columns: list[str]


class DatasetList(BaseModel):
    datasets: list[Dataset]


class Draft(BaseModel):
    sql: str = ""
    notes: str = ""


_pool: AsyncConnectionPool | None = None


async def _configure(conn: psycopg.AsyncConnection) -> None:
    await conn.set_read_only(True)  # every transaction starts READ ONLY (defense in depth, not the boundary)


def make_pool() -> AsyncConnectionPool:
    return AsyncConnectionPool(
        conninfo=os.environ["PG_CONNINFO"],  # host=10.20.2.4 dbname=salesdb user=mcp_reader sslmode=require
        kwargs={"password": os.environ.get("PG_PASSWORD", ""), "application_name": "sales-db-mcp",
                "connect_timeout": 10},
        min_size=1, max_size=5, open=False, configure=_configure, name="sales-db",
    )


def set_pool(pool: AsyncConnectionPool | None) -> None:
    """Tests open their own pool and hand it to the server."""
    global _pool
    _pool = pool


def _system_prompt() -> str:
    views = json.dumps(CATALOG["views"], ensure_ascii=False)
    return ("You write exactly ONE PostgreSQL SELECT statement for Contoso sales analytics. "
            f"Use only these views and columns: {views}. Qualify every view with the schema mcp. "
            "Never modify data. Use ILIKE for text filters and explicit date ranges. "
            "If the views cannot answer the question, return an empty sql and explain why in notes. "
            'Reply with JSON only: {"sql": "...", "notes": "..."}')


def parse_draft(text: str) -> Draft:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        raise ToolError("The SQL writer didn't return JSON. Ask the question again.")
    try:
        return Draft.model_validate_json(match.group(0))
    except ValidationError as err:
        raise ToolError("The SQL writer returned an unexpected format. Ask the question again.") from err


async def write_sql(question: str, previous_sql: str = "", error: str = "") -> Draft:
    messages = [{"role": "system", "content": _system_prompt()}]
    for example in CATALOG.get("examples", []):
        messages.append({"role": "user", "content": example["question"]})
        messages.append({"role": "assistant",
                         "content": json.dumps({"sql": example["sql"], "notes": example.get("notes", "")})})
    messages.append({"role": "user", "content": question})
    if previous_sql:
        messages.append({"role": "user",
                         "content": f"That SQL failed: {error}\nPrevious SQL: {previous_sql}\nReturn corrected JSON."})
    data, _ = await gateway_chat(SQL_ALIAS, messages, max_tokens=2000)
    content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
    return parse_draft(content)


async def run_select(sql: str, max_rows: int) -> tuple[list[str], list[list[str]], bool]:
    if _pool is None:
        raise ToolError("The database connection isn't ready yet. Try again in a moment.")
    async with _pool.connection() as conn:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = '5s'")
            cur = await conn.execute(sql)
            rows = await cur.fetchmany(max_rows + 1)
            columns = [c.name for c in (cur.description or [])]
    return columns, [[as_text(v) for v in row] for row in rows[:max_rows]], len(rows) > max_rows


@mcp.tool(
    title="Ask the sales database",
    annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                                open_world_hint=False),
)
async def ask_sales_data(
    question: Annotated[str, Field(description="The business question in plain language, for example "
                                               "'top 5 products by revenue in Jakarta in Q3 2026'.",
                                   min_length=5, max_length=500)],
    max_rows: Annotated[int, Field(description="Maximum number of rows to return, 1 to 50.", ge=1, le=50)] = 20,
) -> SalesAnswer:
    """Answer questions about Contoso sales: revenue, units and orders by month, product, category, city and channel.
    Writes one read-only SQL query over curated views, runs it and returns the rows with the SQL that ran.
    Don't use it for other topics, for personal customer data or to change data."""
    draft = await write_sql(question)
    if not draft.sql.strip():
        raise ToolError(f"The sales data can't answer this: {draft.notes or 'no matching view'}")
    last_error = ""
    for attempt in (1, 2):  # one self-correction round with the real error message
        try:
            safe_sql = guard(draft.sql, max_rows)
            columns, rows, truncated = await run_select(safe_sql, max_rows)
            log.info("ask_sales_data rows=%s truncated=%s attempt=%s", len(rows), truncated, attempt)  # never log rows
            return SalesAnswer(columns=columns, rows=rows, row_count=len(rows), truncated=truncated,
                               sql=safe_sql, notes=draft.notes)
        except (UnsafeSql, psycopg.Error) as err:
            last_error = (str(err).splitlines() or [type(err).__name__])[0][:300]
            log.warning("ask_sales_data attempt %s failed: %s", attempt, type(err).__name__)
            if attempt == 1:
                draft = await write_sql(question, previous_sql=draft.sql, error=last_error)
                if not draft.sql.strip():
                    break
    raise ToolError(f"No safe answer for this question ({last_error}). Rephrase it or ask for a simpler breakdown.")


@mcp.tool(
    title="List the sales datasets",
    annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                                open_world_hint=False),
)
def list_datasets() -> DatasetList:
    """List the curated sales views that ask_sales_data can use, with a description and the columns of each.
    Use it when the user asks which sales data is available."""
    return DatasetList(datasets=[Dataset(name=name, description=view["description"], columns=list(view["columns"]))
                                 for name, view in CATALOG["views"].items()])


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


class ApiKeyMiddleware:
    """Pure ASGI middleware: requests to /mcp need a valid x-api-key header. Streaming responses are untouched."""

    def __init__(self, app, keys: list[bytes], header: bytes = b"x-api-key") -> None:
        self.app, self.keys, self.header = app, keys, header

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            supplied = dict(scope["headers"]).get(self.header, b"")
            if not any(hmac.compare_digest(supplied, key) for key in self.keys):
                await JSONResponse({"error": "invalid or missing API key"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    pool = make_pool()
    await pool.open(wait=False)  # don't block start-up; tools report a clear error until the database answers
    set_pool(pool)
    try:
        async with mcp.session_manager.run():
            yield
    finally:
        set_pool(None)
        await pool.close()
        await close_gateway()


app = Starlette(
    routes=[Mount("/", app=mcp.streamable_http_app(
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=ALLOWED_HOSTS, allowed_origins=ALLOWED_ORIGINS),
    ))],
    middleware=[Middleware(ApiKeyMiddleware, keys=API_KEYS)],
    lifespan=lifespan,
)
