#!/usr/bin/env bash
# Every check the workshop relies on, run the way CI runs it. Logs go to out/<check>.log, the summary to out/summary.txt.
# Needs uv, jq, Node 24, Docker and PostgreSQL at $PGHOST with the postgres superuser (CI provides a service container).
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
mkdir -p out
: > out/summary.txt
FAILED=0

run() {  # run NAME COMMAND... : logs to out/NAME.log and never stops the script
  local name="$1"; shift
  echo "::group::$name"
  local start=$SECONDS
  if ( cd "$ROOT" && "$@" ) > "$ROOT/out/$name.log" 2>&1; then
    printf 'PASS  %-24s %4ss\n' "$name" "$((SECONDS - start))" | tee -a "$ROOT/out/summary.txt"
  else
    printf 'FAIL  %-24s %4ss\n' "$name" "$((SECONDS - start))" | tee -a "$ROOT/out/summary.txt"
    tail -n 80 "$ROOT/out/$name.log"
    FAILED=$((FAILED + 1))
  fi
  echo "::endgroup::"
}

tools() { uv --version; node --version; npm --version; psql --version; python3 --version; docker --version; jq --version; }
db_load() {
  psql -d salesdb -v ON_ERROR_STOP=1 -f db/001_sales_schema.sql
  psql -d salesdb -v ON_ERROR_STOP=1 -f db/002_mcp_reader.sql
  psql -d salesdb -tAc "SELECT 'sales rows: ' || count(*) FROM sales.sales"
  psql -d salesdb -tAc "SELECT 'orders: ' || count(*) FROM sales.orders"
}
pytest_ok() {  # pytest exit 5 = no tests collected: the starter branch before Lab 3 / Lab 6 skips every module
  local rc=0; "$@" || rc=$?
  if [ "$rc" -eq 5 ]; then echo "No tests collected yet (starter branch): OK"; rc=0; fi
  return "$rc"
}
server_a() {
  cd "$ROOT/servers/llm-gateway-mcp" && uv sync || return 1
  local lint=0; uv run ruff check || lint=1
  pytest_ok uv run pytest -q -rs || return 1
  return "$lint"
}
server_b() {
  cd "$ROOT/servers/sales-db-mcp" && uv sync || return 1
  local lint=0; uv run ruff check || lint=1
  PG_TESTS=1 PG_CONNINFO="host=localhost port=5432 dbname=salesdb user=mcp_reader sslmode=disable" \
    PG_PASSWORD="$PG_READER_PASSWORD" pytest_ok uv run pytest -q -rs || return 1
  return "$lint"
}
expected() {
  [ -f servers/sales-db-mcp/src/sales_db_mcp/sqlguard.py ] || { echo "SKIP: starter branch"; return 0; }
  cd "$ROOT/servers/sales-db-mcp" && \
    PG_CONNINFO="host=localhost port=5432 dbname=salesdb user=mcp_reader sslmode=disable" PG_PASSWORD="$PG_READER_PASSWORD" \
    uv run python ../../tests/eval/compute_expected.py --check > "$ROOT/out/golden-expected.json" && tail -n 1 "$ROOT/out/golden-expected.json"
}
images() {
  local tag
  for s in llm-gateway-mcp sales-db-mcp; do
    tag="contoso/$s:ci"
    docker build -q -t "$tag" "servers/$s" || return 1
  done
  [ -f servers/llm-gateway-mcp/src/llm_gateway_mcp/server.py ] || { echo "SKIP run: starter branch"; return 0; }
  docker run -d --name a-ci -p 18000:8000 -e MCP_API_KEYS=ci-only-key -e MCP_ALLOWED_HOSTS='127.0.0.1:*' \
    -e AIGW_BASE=http://127.0.0.1:9/default contoso/llm-gateway-mcp:ci
  for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:18000/health && break; sleep 1; done
  docker logs a-ci
  curl -fsS http://127.0.0.1:18000/health && docker rm -f a-ci
}

run tools tools
run db-load db_load
run llm-gateway-mcp server_a
run sales-db-mcp server_b
run http-smoke bash tests/smoke/http-smoke.sh
run vm-setup-script bash tests/vm/test-vm-setup.sh
run vm-script-in-sync python3 db/build-vm-setup.py --check
run golden-expected expected
run container-images images

echo
cat "$ROOT/out/summary.txt"
exit "$FAILED"
