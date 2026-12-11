"""Runs every reference_sql in golden.yaml as mcp_reader and prints the expected results as JSON (CI uses it).

  cd servers/sales-db-mcp && uv run python ../../tests/eval/compute_expected.py
Needs PG_CONNINFO and PG_PASSWORD, like the server.
"""
import json
import os
import pathlib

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
