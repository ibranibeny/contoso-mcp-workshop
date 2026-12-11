"""Validate model-written SQL before it reaches PostgreSQL.

Defense in depth only: the PostgreSQL role mcp_reader (SELECT on curated views) is the security boundary.
A regular expression can't do this job: stacked statements, data-modifying CTEs, functions in FROM and dollar quoting
all slip past text matching, so the guard works on the parsed syntax tree.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

ALLOWED_VIEWS = {"mcp.v_sales_monthly", "mcp.v_orders"}
BLOCKED_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "set_config", "current_setting", "query_to_xml", "txid_",
                             "nextval", "setval", "currval")
FORBIDDEN_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock, exp.Command)


class UnsafeSql(ValueError):
    """Raised with a message the SQL writer can act on."""


def _function_name(node: exp.Func) -> str:
    return str(node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def _limit_value(tree: exp.Select) -> int | None:
    limit = tree.args.get("limit")
    value = limit.args.get("expression") if limit is not None else None
    if isinstance(value, exp.Literal) and value.is_int:
        return int(value.name)
    return None


def guard(sql: str, max_rows: int = 50) -> str:
    """Return a safe single SELECT with a row cap of max_rows + 1 (the extra row tells the caller it was truncated)."""
    if not sql or not sql.strip():
        raise UnsafeSql("The SQL is empty.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as err:
        raise UnsafeSql("The SQL doesn't parse. Write one plain PostgreSQL SELECT.") from err
    if len(statements) != 1:
        raise UnsafeSql("Send exactly one statement.")
    tree = statements[0]
    if not isinstance(tree, exp.Query):  # SELECT, UNION, INTERSECT, EXCEPT, with or without WITH
        raise UnsafeSql("Only SELECT queries are allowed.")
    for node in tree.find_all(exp.Expression):  # every node, including CTE bodies and subqueries
        if isinstance(node, FORBIDDEN_NODES):
            raise UnsafeSql(f"{node.key.upper()} isn't allowed. Read only from the listed views.")
        if isinstance(node, exp.Func) and _function_name(node).startswith(BLOCKED_FUNCTION_PREFIXES):
            raise UnsafeSql(f"The function {_function_name(node)} isn't allowed.")
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = ".".join(part for part in (table.db, table.name) if part).lower()
        if not name:
            raise UnsafeSql("Read only from the listed views, not from functions.")
        if name not in cte_names and name not in ALLOWED_VIEWS:
            raise UnsafeSql(f"'{name}' isn't allowed. Use only: {', '.join(sorted(ALLOWED_VIEWS))}.")
    cap = max_rows + 1
    if isinstance(tree, exp.Select):
        current = _limit_value(tree)
        if current is None or current > cap:
            tree = tree.limit(cap)
    else:
        tree = exp.select("*").from_(tree.subquery("q")).limit(cap)
    return tree.sql(dialect="postgres")
