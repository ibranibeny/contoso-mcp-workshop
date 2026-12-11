# Contoso MCP servers: instructions for GitHub Copilot

## What this repository builds
Remote MCP servers that Microsoft Copilot Studio calls over Streamable HTTP. Read `docs/scenario-a-contract.md` and
`docs/scenario-b-contract.md` before you change a server: they are the specification, and the tests enforce them.
- `servers/llm-gateway-mcp` (Scenario A): tool `ask_model` -> Azure AI Gateway aliases (model router, Qwen).
- `servers/sales-db-mcp` (Scenario B): tool `ask_sales_data` -> read-only text-to-SQL over PostgreSQL on an Azure VM.
- Python 3.12, MCP Python SDK 2.x (`from mcp.server import MCPServer`; v1's `FastMCP` import no longer exists), uv,
  Starlette and uvicorn. Endpoint `/mcp` (POST), health probe `/health`. Hosting: Azure Container Apps.

## Before you write code
- Look facts up with the `microsoft-learn` MCP tools or the SDK docs (py.sdk.modelcontextprotocol.io). If the docs are
  silent, say so in the pull request instead of guessing. Many tutorials still show MCP SDK v1 code: don't copy it.
- Write or update the tests first, then the implementation.

## Tool design (Copilot Studio contract)
- Tool names are lower_snake_case verbs. A description says when to use the tool, what it returns and its limits.
- Inputs are flat: one JSON type per property; no nested models, no `$ref`, no `Optional`/`anyOf` (use defaults).
- Numbers use `Field(ge=..., le=...)`, never `gt`/`lt` (Copilot Studio fails on `exclusiveMinimum`).
- Allowed values: `Literal[...]` plus the values repeated in the description (Copilot Studio sends enums as strings).
- Outputs are Pydantic models (they become `structuredContent`), under 20 KB; truncate and say so.
- Errors the model can fix: `raise ToolError("what to change")` from `mcp.server.mcpserver.exceptions`.
- Annotations are honest: read_only_hint, destructive_hint, idempotent_hint, open_world_hint.

## Security rules
- No secrets in code, tests, fixtures, logs, issues or pull requests. Test values start with `test-` or `ci-only-`.
- Check `x-api-key` with `hmac.compare_digest` and accept two keys, so keys can rotate without downtime.
- Never forward the caller's credentials. Call Azure with the managed identity (`AZURE_CLIENT_ID`).
- Databases: the role `mcp_reader` (SELECT on curated views) is the boundary; keep the SQL guard, statement timeout,
  row caps and read-only transactions as defense in depth. Never widen database grants.
- Log tool name, alias, served model, token counts and latency. Never log prompts, answers or query results.

## Definition of done
- `uv run ruff check` and `uv run pytest -q` pass in the server you changed (contract tests included).
- `bash tests/smoke/http-smoke.sh` passes when you changed HTTP behavior.
- README and the contract documents are updated.
