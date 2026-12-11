"""Copilot Studio contract: fail the build when a tool schema would be hidden or break in Copilot Studio."""
from pathlib import Path

import pytest

if not (Path(__file__).parents[1] / "src" / "sales_db_mcp" / "sqlguard.py").exists():
    pytest.skip("Lab 6 creates src/sales_db_mcp/sqlguard.py with GitHub Copilot", allow_module_level=True)

from mcp import Client  # noqa: E402

from sales_db_mcp.server import mcp  # noqa: E402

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
    assert {"ask_sales_data", "list_datasets"} <= {t.name for t in tools}
    for tool in tools:
        assert tool.description and len(tool.description) >= 40, f"{tool.name}: say when to use it"
        assert tool.annotations is not None, f"{tool.name}: set ToolAnnotations"
        assert tool.annotations.read_only_hint is True, f"{tool.name}: this server is read-only"
        schema = tool.input_schema
        assert schema.get("type") == "object"
        for path, key, value in walk(schema):
            assert key not in BANNED, f"{tool.name}: {key} at {path}"
            if key == "type":
                assert isinstance(value, str), f"{tool.name}: more than one type at {path}"
        for name, prop in schema.get("properties", {}).items():
            assert prop.get("description"), f"{tool.name}.{name}: missing description"
            assert prop.get("type") in {"string", "integer", "number", "boolean"}, f"{tool.name}.{name}: keep inputs flat"
