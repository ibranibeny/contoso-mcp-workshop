"""Copilot Studio contract: fail the build when a tool schema would be hidden or break in Copilot Studio."""
from pathlib import Path

import pytest

if not (Path(__file__).parents[1] / "src" / "llm_gateway_mcp" / "server.py").exists():
    pytest.skip("Lab 3 creates src/llm_gateway_mcp/server.py with GitHub Copilot", allow_module_level=True)

from mcp import Client  # noqa: E402

from llm_gateway_mcp.server import mcp  # noqa: E402

BANNED = {"$ref", "$defs", "anyOf", "oneOf", "allOf", "exclusiveMinimum", "exclusiveMaximum"}


def walk(node, path="$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield path, key, value
            yield from walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from walk(value, f"{path}[{i}]")


@pytest.mark.anyio
async def test_tools_follow_the_copilot_studio_contract():
    async with Client(mcp, raise_exceptions=True) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {"ask_model", "list_profiles"}
    for tool in tools:
        assert tool.description and len(tool.description) >= 40, f"{tool.name}: say when to use it"
        assert tool.annotations is not None, f"{tool.name}: set ToolAnnotations"
        schema = tool.input_schema
        assert schema.get("type") == "object"
        for path, key, value in walk(schema):
            assert key not in BANNED, f"{tool.name}: {key} at {path}"
            if key == "type":
                assert isinstance(value, str), f"{tool.name}: more than one type at {path}"
        for name, prop in schema.get("properties", {}).items():
            assert prop.get("description"), f"{tool.name}.{name}: missing description"
            assert prop.get("type") in {"string", "integer", "number", "boolean"}, f"{tool.name}.{name}: keep inputs flat"
