# Contoso MCP workshop: build MCP servers with GitHub Copilot for Microsoft Copilot Studio

Companion repository for the Level 400 hands-on workshop. You build two MCP (Model Context Protocol) servers with
GitHub Copilot, deploy them to Azure Container Apps and connect them to a Microsoft Copilot Studio agent.
All names are fictitious (Contoso).

| Server | Scenario | Tools |
|---|---|---|
| `servers/llm-gateway-mcp` | A: Copilot Studio -> MCP (API key) -> Azure AI Gateway -> Foundry model router (GPT-6, Grok) or a separate Qwen deployment | `ask_model`, `list_profiles` |
| `servers/sales-db-mcp` | B: Copilot Studio -> MCP (API key) -> PostgreSQL on an Azure VM, text-to-SQL inside the server | `ask_sales_data`, `list_datasets` |

## Branches
- `main`: the workshop starter. The harness kit, contracts, tests, database scripts and most of Scenario B are ready.
  In the labs you build `servers/llm-gateway-mcp/src/llm_gateway_mcp/server.py` (Lab 3) and
  `servers/sales-db-mcp/src/sales_db_mcp/sqlguard.py` (Lab 6) with GitHub Copilot. Their tests are skipped until the
  files exist.
- `solution`: the reference implementation. CI runs every check on it.

## Layout
```
.github/                     harness kit: copilot-instructions.md, instructions/, agents/mcp-builder.agent.md,
                             skills/copilot-studio-mcp-contract/, prompts/, workflows/ (CI, Copilot setup steps)
.mcp.json                    MCP servers for VS Code and Copilot CLI (Microsoft Learn MCP Server)
.devcontainer/               Python 3.12, Node 24, Azure CLI, GitHub CLI, uv
docs/                        scenario-a-contract.md, scenario-b-contract.md, lab7-issue.md
servers/llm-gateway-mcp/     Scenario A server, tests, Dockerfile
servers/sales-db-mcp/        Scenario B server, SQL guard, catalog, tests, Dockerfile
db/                          001_sales_schema.sql, 002_mcp_reader.sql, vm-setup.sh (generated), build-vm-setup.py
tests/smoke/                 fake Azure AI Gateway + HTTP smoke test (both MCP protocol eras, MCP Inspector CLI)
tests/vm/                    runs db/vm-setup.sh in a clean Ubuntu 24.04 container
tests/eval/                  golden questions and the evaluation script for ask_sales_data
infra/variables.example.sh   workshop settings; infra/restore-state.sh recomputes derived values
scripts/ci.sh                every check, the way CI runs it
```

## Run the tests
```bash
cd servers/llm-gateway-mcp && uv sync && uv run pytest -q
cd servers/sales-db-mcp && uv sync && uv run pytest -q   # database tests need PG_TESTS=1 and a loaded PostgreSQL
```
`scripts/ci.sh` runs everything CI runs (needs PostgreSQL, Docker, jq and Node 24).

## Security notes
- No secrets in this repository. CI uses throwaway values that start with `ci-only-` for a disposable database.
- The MCP servers compare API keys in constant time and accept two keys for rotation. In Azure the keys live in Key
  Vault and reach the container through a Container Apps secret reference.
- `mcp_reader` can read curated views only. The SQL guard and read-only transactions are defense in depth.
