# Scenario B contract: sales-db-mcp

`servers/sales-db-mcp` answers business questions from PostgreSQL on an Azure VM with text-to-SQL inside the server.

```
Copilot Studio --(x-api-key)--> sales-db-mcp --(private VNet, TLS, role mcp_reader)--> PostgreSQL on vm-pg01
                                     +--(managed identity)--> Azure AI Gateway alias that writes the SQL
```

**The database role is the security boundary.** `mcp_reader` can read the views in schema `mcp` and nothing else
(see `db/002_mcp_reader.sql`). The prompt rules and the SQL guard reduce mistakes; they don't make unsafe SQL safe.

## Pipeline inside `ask_sales_data`
1. `write_sql(question)` sends the catalog (`catalog.yaml`: views, column meanings, examples) and the question to the
   gateway alias `SQL_ALIAS` (default `router-quality`) and parses `{"sql": ..., "notes": ...}`.
2. Empty `sql` means the views can't answer: raise `ToolError` with the notes.
3. `guard(sql, max_rows)` (`sqlguard.py`) validates and rewrites the SQL (policy below).
4. `run_select(sql, max_rows)` runs it in a READ ONLY transaction with `statement_timeout` 5 s, fetches `max_rows + 1`.
5. On `UnsafeSql` or a database error: one correction round with the error message; then `ToolError`.
6. Return `columns`, `rows` (text), `row_count`, `truncated`, `sql`, `notes`. Never log rows.

## SQL guard policy (`sqlguard.py`, built in Lab 6)
`guard(sql: str, max_rows: int = 50) -> str` returns safe SQL or raises `UnsafeSql(ValueError)` with a message the
SQL writer can act on. It must work on the parsed syntax tree (use `sqlglot` with `read="postgres"`), not on text:
- exactly one statement, and it is a query (SELECT, or a set operation such as UNION; WITH allowed)
- no INSERT, UPDATE, DELETE, MERGE, SELECT INTO, row locks (FOR UPDATE) or unparsed commands anywhere in the tree,
  including inside CTEs
- no function whose name starts with `pg_`, `lo_`, `dblink`, `set_config`, `current_setting`, `query_to_xml`,
  `txid_`, `nextval`, `setval` or `currval`
- every table is a CTE name or one of `mcp.v_sales_monthly`, `mcp.v_orders`; functions in FROM are rejected
- row cap: a SELECT gets `LIMIT max_rows + 1` unless it already has a smaller literal limit; a set operation is
  wrapped as `SELECT * FROM (...) AS q LIMIT max_rows + 1`
`servers/sales-db-mcp/tests/test_sqlguard.py` lists the hostile inputs that must fail.

## Tools
| Tool | Inputs | Output | Annotations |
|---|---|---|---|
| `ask_sales_data` | `question` (string, 5-500), `max_rows` (integer 1-50, default 20) | see pipeline step 6 | read-only, idempotent, closed world |
| `list_datasets` | none | `datasets` = list of `{name, description, columns}` from the catalog | read-only, idempotent |

## Settings
Same API-key, host, gateway and logging variables as Scenario A, plus:
| Variable | Meaning |
|---|---|
| `PG_CONNINFO` | `host=10.20.2.4 port=5432 dbname=salesdb user=mcp_reader sslmode=require` |
| `PG_PASSWORD` | the `mcp_reader` password (Container Apps secret referencing Key Vault) |
| `SQL_ALIAS` | gateway alias that writes the SQL, default `router-quality` |
