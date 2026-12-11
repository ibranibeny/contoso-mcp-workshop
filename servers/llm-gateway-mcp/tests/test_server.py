"""Behaviour of llm-gateway-mcp, as specified in docs/scenario-a-contract.md."""
from pathlib import Path

import pytest

if not (Path(__file__).parents[1] / "src" / "llm_gateway_mcp" / "server.py").exists():
    pytest.skip("Lab 3 creates src/llm_gateway_mcp/server.py with GitHub Copilot", allow_module_level=True)

import httpx  # noqa: E402
from mcp import Client  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from llm_gateway_mcp import server  # noqa: E402


def reply(model="gpt-6-luna-2026-09-22", usage=None, served=""):
    usage = usage or {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    return {"model": model, "choices": [{"message": {"content": "ok"}}], "usage": usage}, served


@pytest.mark.anyio
@pytest.mark.parametrize("profile,alias", [
    ("balanced", "router-balanced"), ("quality", "router-quality"), ("cost", "router-cost"), ("private", "qwen"),
])
async def test_each_profile_uses_its_gateway_alias(monkeypatch, profile, alias):
    seen = {}

    async def fake_gateway_chat(alias_used, messages, max_tokens):
        seen["alias"] = alias_used
        return reply()

    monkeypatch.setattr(server, "gateway_chat", fake_gateway_chat)
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("ask_model", {"task": "Reply with ok", "profile": profile})
    assert not result.is_error
    assert seen["alias"] == alias
    assert result.structured_content["alias"] == alias
    assert result.structured_content["profile"] == profile


@pytest.mark.anyio
async def test_served_model_prefers_the_gateway_header(monkeypatch):
    async def fake_gateway_chat(alias, messages, max_tokens):
        return reply(model="model-router", served="grok-4-1-fast-reasoning")

    monkeypatch.setattr(server, "gateway_chat", fake_gateway_chat)
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("ask_model", {"task": "Reply with ok"})
    assert result.structured_content["served_model"] == "grok-4-1-fast-reasoning"


def test_reasoning_tokens_outside_completion_are_billed():
    assert server.billable_output_tokens({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 40}) == 30
    assert server.billable_output_tokens({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}) == 5
    assert server.billable_output_tokens({}) == 0


@pytest.mark.anyio
async def test_unknown_profile_is_a_tool_error():
    async with Client(server.mcp) as client:
        result = await client.call_tool("ask_model", {"task": "Reply with ok", "profile": "fastest"})
    assert result.is_error


@pytest.mark.anyio
async def test_gateway_request_shape_and_token(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read()
        return httpx.Response(200, json=reply(model="qwen3-4b")[0], headers={"x-ms-served-model": "qwen3-4b"})

    monkeypatch.setenv("AIGW_TEST_TOKEN", "unit-test-token")
    server.set_http_client(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        async with Client(server.mcp, raise_exceptions=True) as client:
            result = await client.call_tool("ask_model", {"task": "Summarise", "content": "text", "profile": "private"})
    finally:
        server.set_http_client(None)
    assert seen["url"] == "http://gateway.test/default/models/openai/v1/chat/completions"
    assert seen["auth"] == "Bearer unit-test-token"
    assert b'"model":"qwen"' in seen["body"].replace(b" ", b"")
    assert b"max_tokens" in seen["body"]
    assert result.structured_content["served_model"] == "qwen3-4b"


@pytest.mark.anyio
async def test_router_profiles_send_max_completion_tokens(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.read()
        return httpx.Response(200, json=reply()[0])

    monkeypatch.setenv("AIGW_TEST_TOKEN", "unit-test-token")
    server.set_http_client(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        async with Client(server.mcp, raise_exceptions=True) as client:
            await client.call_tool("ask_model", {"task": "Reply with ok", "profile": "quality"})
    finally:
        server.set_http_client(None)
    assert b"max_completion_tokens" in seen["body"]


@pytest.mark.anyio
async def test_gateway_token_limit_becomes_an_actionable_error(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Token limit exceeded"}})

    monkeypatch.setenv("AIGW_TEST_TOKEN", "unit-test-token")
    server.set_http_client(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        async with Client(server.mcp) as client:
            result = await client.call_tool("ask_model", {"task": "Reply with ok"})
    finally:
        server.set_http_client(None)
    assert result.is_error
    assert "token limit" in result.content[0].text.lower()


@pytest.mark.anyio
async def test_list_profiles():
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool("list_profiles", {})
    names = {p["name"] for p in result.structured_content["profiles"]}
    assert names == {"balanced", "quality", "cost", "private"}


def test_mcp_endpoint_requires_a_valid_api_key():
    with TestClient(server.app) as http:
        assert http.get("/health").status_code == 200
        assert http.post("/mcp", json={}).status_code == 401
        assert http.post("/mcp", json={}, headers={"x-api-key": "wrong"}).status_code == 401
        assert http.post("/mcp", json={}, headers={"x-api-key": "test-key-2"}).status_code != 401
