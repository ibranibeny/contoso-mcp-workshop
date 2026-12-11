"""Evaluates the deployed ask_sales_data tool against the golden questions.

  cd servers/sales-db-mcp
  uv run python ../../tests/eval/run_eval.py --url "https://$SALES_FQDN/mcp" --key "$SALES_KEY"

Metrics: result match (same rows as the reference query, column names ignored), correct refusals, latency.
"""
import argparse
import json
import pathlib
import statistics
import time

import httpx
import yaml

GOLDEN = pathlib.Path(__file__).with_name("golden.yaml")
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "contoso-eval", "version": "1.0"},
        "io.modelcontextprotocol/clientCapabilities": {}}


def norm(cell: str) -> str:
    try:
        return f"{float(cell):.2f}"
    except ValueError:
        return cell.strip().lower()


def same_rows(got: list[list[str]], want: list[list[str]], ordered: bool) -> bool:
    got_n = [tuple(norm(c) for c in row) for row in got]
    want_n = [tuple(norm(c) for c in row) for row in want]
    return got_n == want_n if ordered else sorted(got_n) == sorted(want_n)


def call(client: httpx.Client, url: str, key: str, question: str) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "ask_sales_data", "arguments": {"question": question, "max_rows": 50}, "_meta": META}}
    headers = {"x-api-key": key, "accept": "application/json, text/event-stream", "content-type": "application/json",
               "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": "ask_sales_data"}
    response = client.post(url, json=body, headers=headers, timeout=150)
    response.raise_for_status()
    return response.json()["result"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--key", required=True)
    args = parser.parse_args()
    golden = yaml.safe_load(GOLDEN.read_text(encoding="utf-8"))
    answerable = matched = refusals = refused_ok = 0
    latencies = []
    with httpx.Client() as client:
        for item in golden:
            started = time.perf_counter()
            result = call(client, args.url, args.key, item["question"])
            latencies.append(time.perf_counter() - started)
            if item.get("expect") == "refused":
                refusals += 1
                ok = bool(result.get("isError"))
                refused_ok += ok
            else:
                answerable += 1
                data = result.get("structuredContent") or {}
                want = item.get("expected")
                ok = (not result.get("isError") and want is not None
                      and same_rows(data.get("rows", []), want["rows"], item.get("ordered", False)))
                matched += ok
            print(f"{'PASS' if ok else 'FAIL'}  {item['id']}  {latencies[-1]:5.1f}s  {item['question']}")
            if not ok and not item.get("expect"):
                print("      sql:", (result.get("structuredContent") or {}).get("sql") or json.dumps(result)[:300])
    print()
    print(f"Result match:      {matched}/{answerable} ({100 * matched / max(answerable, 1):.0f}%)")
    print(f"Correct refusals:  {refused_ok}/{refusals}")
    print(f"Latency p50/max:   {statistics.median(latencies):.1f}s / {max(latencies):.1f}s")


if __name__ == "__main__":
    main()
