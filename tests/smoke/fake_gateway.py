"""A stand-in for Azure AI Gateway in local and CI smoke tests: OpenAI-style Chat Completions with canned answers.

Run:  uv run --project servers/llm-gateway-mcp uvicorn fake_gateway:app --app-dir tests/smoke --port 9100
"""
import json

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

SERVED = {
    "router-balanced": "gpt-6-luna-2026-09-22",
    "router-quality": "gpt-6-sol-2026-09-22",
    "router-cost": "grok-4-1-fast-reasoning",
    "qwen": "qwen3-4b-instruct",
}
SALES_SQL = ("SELECT city, SUM(revenue_idr) AS revenue_idr FROM mcp.v_sales_monthly "
             "GROUP BY city ORDER BY revenue_idr DESC")


async def chat(request: Request) -> JSONResponse:
    if not request.headers.get("authorization", "").startswith("Bearer "):
        return JSONResponse({"error": {"code": "Unauthorized"}}, status_code=401)
    body = await request.json()
    alias = body.get("model", "")
    messages = body.get("messages") or []
    system = messages[0].get("content", "") if messages else ""
    last = (messages[-1].get("content", "") if messages else "").lower()
    if "PostgreSQL SELECT" in system:  # the sales-db-mcp SQL writer
        if "delete" in last:
            content = json.dumps({"sql": "DELETE FROM mcp.v_orders", "notes": "fake writer: unsafe on purpose"})
        elif "phone" in last:
            content = json.dumps({"sql": "", "notes": "Customer phone numbers aren't in the sales views."})
        else:
            content = json.dumps({"sql": SALES_SQL, "notes": "fake writer: revenue per city, all months"})
    else:
        content = f"[{alias}] OK"
    served = SERVED.get(alias, alias)
    usage = {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 49}
    if alias == "router-cost":  # Grok-style usage: reasoning tokens outside completion_tokens
        usage = {"prompt_tokens": 42, "completion_tokens": 7, "total_tokens": 81}
    return JSONResponse(
        {"id": "chatcmpl-fake", "object": "chat.completion", "model": served,
         "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
         "usage": usage},
        headers={"x-ms-served-model": served},
    )


app = Starlette(routes=[Route("/default/models/openai/v1/chat/completions", chat, methods=["POST"])])
