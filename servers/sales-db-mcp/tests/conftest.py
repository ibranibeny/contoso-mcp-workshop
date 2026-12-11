import os

# Settings the server reads at import time. Test-only values: never use them anywhere else.
os.environ.setdefault("MCP_API_KEYS", "test-key-1,test-key-2")
os.environ.setdefault("MCP_ALLOWED_HOSTS", "testserver,127.0.0.1:*,localhost:*")
os.environ.setdefault("AIGW_BASE", "http://gateway.test/default")
os.environ.setdefault("PG_CONNINFO", "host=localhost port=5432 dbname=salesdb user=mcp_reader sslmode=disable")

import pytest  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"
