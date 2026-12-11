#!/usr/bin/env bash
# Starts a fake Azure AI Gateway and both MCP servers on this machine, then calls them over HTTP the way Copilot Studio
# and MCP Inspector do: both protocol eras (2026-07-28 and 2025-era initialize), API keys, Host checks, tools.
# Needs uv, jq, curl, Node 24 (MCP Inspector) and, for sales-db-mcp, PostgreSQL loaded with db/*.sql.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$PWD"
INSPECTOR="${INSPECTOR:-@modelcontextprotocol/inspector@2.19.0}"
KEY="smoke-key-1"
FAILS=0
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; FAILS=$((FAILS + 1)); }
trap 'pkill -f "uvicorn .*--port 9100" || true; pkill -f "uvicorn .*--port 8000" || true; pkill -f "uvicorn .*--port 8001" || true' EXIT

have_a=0; have_b=0
[ -f servers/llm-gateway-mcp/src/llm_gateway_mcp/server.py ] && have_a=1
[ -f servers/sales-db-mcp/src/sales_db_mcp/sqlguard.py ] && have_b=1
if [ "$have_a$have_b" = "00" ]; then echo "SKIP: no server implemented yet (starter branch)"; exit 0; fi

export MCP_API_KEYS="$KEY,smoke-key-2" MCP_ALLOWED_HOSTS="127.0.0.1:*,localhost:*" \
  AIGW_BASE="http://127.0.0.1:9100/default" AIGW_TEST_TOKEN="smoke-token" LOG_LEVEL=WARNING

uv sync -q --project servers/llm-gateway-mcp
servers/llm-gateway-mcp/.venv/bin/uvicorn fake_gateway:app --app-dir tests/smoke --port 9100 --log-level warning &

wait_for() { for _ in $(seq 1 60); do curl -fsS "$1" > /dev/null 2>&1 && return 0; sleep 1; done; return 1; }

META='{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientInfo":{"name":"smoke","version":"1.0"},"io.modelcontextprotocol/clientCapabilities":{}}'

# mcp26 URL METHOD PARAMS_JSON [NAME]  -> 2026-07-28 request; body in /tmp/body.json, prints the HTTP status
mcp26() {
  local url="$1" method="$2" params="$3" name="${4:-}"
  local body headers=(-H "content-type: application/json" -H "accept: application/json, text/event-stream"
                      -H "x-api-key: $KEY" -H "MCP-Protocol-Version: 2026-07-28" -H "Mcp-Method: $method")
  [ -n "$name" ] && headers+=(-H "Mcp-Name: $name")
  body="$(jq -nc --arg m "$method" --argjson p "$params" --argjson meta "$META" \
          '{jsonrpc: "2.0", id: 1, method: $m, params: ($p + {_meta: $meta})}')"
  curl -sS -o /tmp/body.json -w '%{http_code}' "$url" "${headers[@]}" -d "$body"
}

if [ "$have_a" = 1 ]; then
  echo "== llm-gateway-mcp"
  uv sync -q --project servers/llm-gateway-mcp
  (cd servers/llm-gateway-mcp && exec .venv/bin/uvicorn llm_gateway_mcp.server:app --port 8000 --log-level warning) &
  A="http://127.0.0.1:8000"
  wait_for "$A/health" && pass "health answers without a key" || fail "health"
  code="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$A/mcp" -H 'content-type: application/json' -d '{}')"
  [ "$code" = 401 ] && pass "no key -> 401" || fail "no key -> $code"
  code="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$A/mcp" -H 'x-api-key: nope' -d '{}')"
  [ "$code" = 401 ] && pass "wrong key -> 401" || fail "wrong key -> $code"
  code="$(curl -s -o /dev/null -w '%{http_code}' -X POST "$A/mcp" -H "x-api-key: $KEY" -H 'Host: evil.example.com' \
          -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' -d '{}')"
  [ "$code" = 421 ] && pass "unknown Host -> 421" || fail "unknown Host -> $code"

  code="$(mcp26 "$A/mcp" tools/list '{}')"; echo "   tools/list (2026-07-28): HTTP $code"; cat /tmp/body.json; echo
  [ "$code" = 200 ] && jq -e '.result.tools | map(.name) | index("ask_model")' /tmp/body.json > /dev/null \
    && pass "tools/list (2026-07-28)" || fail "tools/list (2026-07-28)"

  code="$(mcp26 "$A/mcp" tools/call '{"name":"ask_model","arguments":{"task":"Reply with OK","profile":"private"}}' ask_model)"
  echo "   tools/call: HTTP $code"; cat /tmp/body.json; echo
  [ "$code" = 200 ] && jq -e '.result.structuredContent.alias == "qwen" and .result.structuredContent.served_model == "qwen3-4b-instruct"' /tmp/body.json > /dev/null \
    && pass "tools/call ask_model private -> qwen" || fail "tools/call ask_model private"

  code="$(mcp26 "$A/mcp" tools/call '{"name":"ask_model","arguments":{"task":"Reply with OK","profile":"cost"}}' ask_model)"
  [ "$code" = 200 ] && jq -e '.result.structuredContent.output_tokens == 39' /tmp/body.json > /dev/null \
    && pass "reasoning tokens outside completion_tokens are billed (7 + 32)" || fail "billable tokens: $(cat /tmp/body.json)"

  init='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"smoke-legacy","version":"1.0"}}}'
  code="$(curl -sS -o /tmp/body.json -w '%{http_code}' "$A/mcp" -H 'content-type: application/json' \
          -H 'accept: application/json, text/event-stream' -H "x-api-key: $KEY" -d "$init")"
  echo "   initialize (2025-11-25): HTTP $code"; cat /tmp/body.json; echo
  [ "$code" = 200 ] && jq -e '.result.protocolVersion' /tmp/body.json > /dev/null \
    && pass "2025-era initialize accepted" || fail "2025-era initialize"
  legacy_list='{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'
  code="$(curl -sS -o /tmp/body.json -w '%{http_code}' "$A/mcp" -H 'content-type: application/json' \
          -H 'accept: application/json, text/event-stream' -H "x-api-key: $KEY" -H 'MCP-Protocol-Version: 2025-11-25' \
          -d "$legacy_list")"
  [ "$code" = 200 ] && grep -q ask_model /tmp/body.json && pass "2025-era tools/list" || fail "2025-era tools/list -> $code $(head -c 300 /tmp/body.json)"

  echo "   MCP Inspector CLI ($INSPECTOR)"
  if npx -y "$INSPECTOR" --cli "$A/mcp" --transport http --header "x-api-key: $KEY" --method tools/list > /tmp/insp.txt 2>&1 \
       && grep -q ask_model /tmp/insp.txt; then pass "Inspector CLI tools/list"; else fail "Inspector CLI tools/list"; fi
  cat /tmp/insp.txt | head -c 2000; echo
  if npx -y "$INSPECTOR" --cli "$A/mcp" --transport http --header "x-api-key: $KEY" --method tools/call \
       --tool-name ask_model --tool-arg task="Reply with OK" --tool-arg profile=cost > /tmp/insp.txt 2>&1 \
       && grep -q router-cost /tmp/insp.txt; then pass "Inspector CLI tools/call"; else fail "Inspector CLI tools/call"; fi
  cat /tmp/insp.txt | head -c 2000; echo
fi

if [ "$have_b" = 1 ]; then
  echo "== sales-db-mcp"
  export PG_CONNINFO="${PG_CONNINFO:-host=localhost port=5432 dbname=salesdb user=mcp_reader sslmode=disable}"
  export PG_PASSWORD="${PG_PASSWORD:-${PG_READER_PASSWORD:-}}"
  uv sync -q --project servers/sales-db-mcp
  (cd servers/sales-db-mcp && exec .venv/bin/uvicorn sales_db_mcp.server:app --port 8001 --log-level warning) &
  B="http://127.0.0.1:8001"
  wait_for "$B/health" && pass "health" || fail "health"
  sleep 2
  code="$(mcp26 "$B/mcp" tools/call '{"name":"ask_sales_data","arguments":{"question":"Revenue per city","max_rows":5}}' ask_sales_data)"
  echo "   ask_sales_data: HTTP $code"; cat /tmp/body.json; echo
  [ "$code" = 200 ] && jq -e '.result.structuredContent.row_count == 5 and .result.structuredContent.rows[0][0] == "Jakarta"' /tmp/body.json > /dev/null \
    && pass "ask_sales_data answers from PostgreSQL" || fail "ask_sales_data"
  code="$(mcp26 "$B/mcp" tools/call '{"name":"ask_sales_data","arguments":{"question":"Delete last month orders"}}' ask_sales_data)"
  echo "   unsafe request: HTTP $code"; cat /tmp/body.json; echo
  [ "$code" = 200 ] && jq -e '.result.isError == true' /tmp/body.json > /dev/null \
    && pass "unsafe SQL is refused after one correction round" || fail "unsafe SQL refusal"
  code="$(mcp26 "$B/mcp" tools/call '{"name":"ask_sales_data","arguments":{"question":"Show the customers phone numbers"}}' ask_sales_data)"
  [ "$code" = 200 ] && jq -e '.result.isError == true' /tmp/body.json > /dev/null \
    && pass "out-of-scope question is refused" || fail "out-of-scope refusal"
fi

echo "== $FAILS failure(s)"
[ "$FAILS" -eq 0 ]
