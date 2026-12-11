"""Azure AI Gateway client: Chat Completions with the managed identity's Microsoft Entra token."""
from __future__ import annotations

import logging
import os

import httpx

from mcp.server.mcpserver.exceptions import ToolError

log = logging.getLogger("sales_db_mcp.gateway")
_http: httpx.AsyncClient | None = None
_credential = None


def set_http_client(client: httpx.AsyncClient | None) -> None:
    global _http
    _http = client


async def _token() -> str:
    test_token = os.environ.get("AIGW_TEST_TOKEN")  # local and CI smoke tests only; never set it in Azure
    if test_token:
        return test_token
    global _credential
    if _credential is None:
        from azure.identity.aio import DefaultAzureCredential

        _credential = DefaultAzureCredential(managed_identity_client_id=os.environ.get("AZURE_CLIENT_ID"))
    token = await _credential.get_token(os.environ.get("AIGW_SCOPE", "https://ai.gateway.azure.com/.default"))
    return token.token


async def gateway_chat(alias: str, messages: list[dict], max_tokens: int) -> tuple[dict, str]:
    base = os.environ.get("AIGW_BASE", "").rstrip("/")
    if not base:
        raise ToolError("The model gateway isn't configured on this server (AIGW_BASE). Tell the administrator.")
    global _http
    if _http is None:
        _http = httpx.AsyncClient(timeout=httpx.Timeout(float(os.environ.get("UPSTREAM_TIMEOUT_S", "60")), connect=10.0))
    body: dict = {"model": alias, "messages": messages}
    body["max_tokens" if alias == "qwen" else "max_completion_tokens"] = max_tokens
    try:
        response = await _http.post(f"{base}/models/openai/v1/chat/completions",
                                    headers={"authorization": f"Bearer {await _token()}"}, json=body)
    except httpx.TimeoutException as err:
        raise ToolError("Writing the SQL took too long. Ask a simpler question.") from err
    if response.status_code == 429:
        raise ToolError("The gateway token limit for this server was reached. Wait a minute, then try again.")
    if response.status_code >= 400:
        log.warning("gateway returned HTTP %s for alias %s", response.status_code, alias)
        raise ToolError(f"The model gateway returned HTTP {response.status_code}. Try again later.")
    return response.json(), response.headers.get("x-ms-served-model", "")


async def close_gateway() -> None:
    global _http, _credential
    if _http is not None:
        await _http.aclose()
        _http = None
    if _credential is not None:
        await _credential.close()
        _credential = None
