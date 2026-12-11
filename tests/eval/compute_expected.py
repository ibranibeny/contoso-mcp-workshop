"""Runs every reference_sql in golden.yaml as mcp_reader and prints the results as JSON.

  cd servers/sales-db-mcp && uv run python ../../tests/eval/compute_expected.py [--check]
--check (CI) also fails when a result differs from the "expected" rows stored in golden.yaml.
Needs PG_CONNINFO and PG_PASSWORD, like the server.
"""
import json
import os
import pathlib
import sys

import psycopg
import yaml

from sales_db_mcp.formatting import as_text

GOLDEN = pathlib.Path(__file__).with_name("golden.yaml")
out = {}
with psycopg.connect(os.environ["PG_CONNINFO"], password=os.environ.get("PG_PASSWORD", "")) as conn:
    for item in yaml.safe_load(GOLDEN.read_text(encoding="utf-8")):
        if "reference_sql" not in item:
            continue
        cur = conn.execute(item["reference_sql"])
        out[item["id"]] = {"columns": [c.name for c in cur.description],
                           "rows": [[as_text(v) for v in row] for row in cur.fetchall()]}
print(json.dumps(out, indent=1, ensure_ascii=False))
if "--check" in sys.argv:
    drift = [item["id"] for item in yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
             if item["id"] in out and (item.get("expected") or {}).get("rows") != out[item["id"]]["rows"]]
    if drift:
        sys.exit(f"golden.yaml expected rows differ from the database for: {', '.join(drift)}")
    print(f"golden.yaml matches the database ({len(out)} reference queries)")
