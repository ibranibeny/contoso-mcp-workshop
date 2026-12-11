"""llm-gateway-mcp: governed model access for Copilot Studio through Azure AI Gateway.

Copilot Studio --(x-api-key)--> this MCP server --(managed identity token)--> Azure AI Gateway alias
  balanced / quality / cost -> Foundry model router deployments (GPT-6 and Grok subset)
  private                   -> a separate Qwen deployment (Qwen is not in the model router pool)
Specification: docs/scenario-a-contract.md
"""
import hmac
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("llm_gateway_mcp")


def _csv(name: str, required: bool = True) -> list[str]:
    values = [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]
    if required and not values:
        raise RuntimeError(f"Set the {name} environment variable")
    return values


API_KEYS = [k.encode() for k in _csv("MCP_API_KEYS")]  # two keys allow rotation without downtime
ALLOWED_HOSTS = _csv("MCP_ALLOWED_HOSTS")
ALLOWED_ORIGINS = _csv("MCP_ALLOWED_ORIGINS", required=False)

PROFILES: dict[str, tuple[str, str]] = {
    "balanced": ("router-balanced", "Model router, Balanced mode: the best quality per cost from the GPT-6 and Grok subset."),
    "quality": ("router-quality", "Model router, Quality mode: the highest-quality model for the prompt; cost is ignored."),
    "cost": ("router-cost", "Model router, Cost mode: the cheapest model within a wider quality band."),
    "private": ("qwen", "Self-hosted Qwen: confidential text stays on Contoso-managed compute."),
}

_http: httpx.AsyncClient | None = None
_credential = None

mcp = MCPServer(
    "contoso-llm-gateway",
    instructions="Governed access to Contoso model profiles through Azure AI Gateway.",
    version="1.0.0",
)


class ModelAnswer(BaseModel):
    answer: str = Field(description="The model's answer.")
    profile: str = Field(description="Profile used: balanced, quality, cost or private.")
    alias: str = Field(description="Azure AI Gateway alias that served the request.")
    served_model: str = Field(description="Model that actually answered.")
    input_tokens: int = Field(description="Prompt tokens.")
    output_tokens: int = Field(description="Billable output tokens, including reasoning tokens.")
    latency_ms: int = Field(description="Latency of the model call in milliseconds.")


class Profile(BaseModel):
    name: str
    alias: str
    about: str


class ProfileList(BaseModel):
    profiles: list[Profile]


def set_http_client(client: httpx.AsyncClient | None) -> None:
    """Replace the HTTP client (tests use httpx.MockTransport)."""
    global _http
    _http = client


def _client() -> httpx.AsyncClient:
    global _http
    if _http is None:
        timeout = float(os.environ.get("UPSTREAM_TIMEOUT_S", "90"))  # stay under Copilot Studio's tool-call limit
        _http = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0))
    return _http


async def _gateway_token() -> str:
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
    """One Chat Completions call through Azure AI Gateway. Returns the JSON body and the x-ms-served-model header."""
    base = os.environ.get("AIGW_BASE", "").rstrip("/")
    if not base:
        raise ToolError("The model gateway isn't configured on this server (AIGW_BASE). Tell the administrator.")
    body: dict = {"model": alias, "messages": messages}
    # Reasoning models behind model router take max_completion_tokens; the OpenAI-compatible Qwen server takes max_tokens.
    body["max_tokens" if alias == "qwen" else "max_completion_tokens"] = max_tokens
    try:
        response = await _client().post(
            f"{base}/models/openai/v1/chat/completions",
            headers={"authorization": f"Bearer {await _gateway_token()}"},
            json=body,
        )
    except httpx.TimeoutException as err:
        raise ToolError("The model took too long to answer. Try a shorter task or the 'cost' profile.") from err
    if response.status_code == 429:
        raise ToolError("The gateway token limit for this server was reached. Wait a minute, then try again.")
    if response.status_code in (401, 403):
        log.warning("gateway refused the server identity: HTTP %s", response.status_code)
        raise ToolError("The gateway refused this server's identity. Tell the administrator (AI Gateway Models User).")
    if response.status_code >= 400:
        log.warning("gateway returned HTTP %s for alias %s", response.status_code, alias)
        raise ToolError(f"The model gateway returned HTTP {response.status_code}. Try again or choose another profile.")
    return response.json(), response.headers.get("x-ms-served-model", "")


def billable_output_tokens(usage: dict) -> int:
    """Grok in Foundry reports reasoning tokens outside completion_tokens; count the gap as output."""
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    total = int(usage.get("total_tokens") or 0)
    return completion + max(0, total - prompt - completion)


@mcp.tool(
    title="Ask a governed model",
    annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=False,
                                open_world_hint=False),
)
async def ask_model(
    task: Annotated[str, Field(description="What the model must do, in one or two sentences.",
                               min_length=3, max_length=2000)],
    content: Annotated[str, Field(description="The text the task applies to. Leave empty if there is none.",
                                  max_length=60000)] = "",
    profile: Annotated[
        Literal["balanced", "quality", "cost", "private"],
        Field(description="balanced (default), quality (hard reasoning), cost (simple, high volume) or "
                          "private (confidential text, self-hosted Qwen)."),
    ] = "balanced",
    max_output_tokens: Annotated[int, Field(description="Upper limit for the answer, 256 to 8000 tokens.",
                                            ge=256, le=8000)] = 2000,
) -> ModelAnswer:
    """Send a drafting, summarising, translating or analysis task to Contoso's governed models through Azure AI
    Gateway and return the answer with the model that served it. Use it when the user asks for a specific quality,
    cost or privacy level, or wants a second opinion from another model."""
    alias = PROFILES[profile][0]
    messages = [
        {"role": "system", "content": "You are a careful assistant for Contoso employees. Answer in the user's language."},
        {"role": "user", "content": f"{task}\n\n{content}".strip()},
    ]
    started = time.perf_counter()
    data, served_header = await gateway_chat(alias, messages, max_output_tokens)
    latency_ms = int((time.perf_counter() - started) * 1000)
    usage = data.get("usage") or {}
    choice = (data.get("choices") or [{}])[0]
    answer = (choice.get("message") or {}).get("content") or ""
    result = ModelAnswer(
        answer=answer[:12000],
        profile=profile,
        alias=alias,
        served_model=served_header or data.get("model") or "unknown",
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=billable_output_tokens(usage),
        latency_ms=latency_ms,
    )
    # Never log prompts or answers: only what operations needs.
    log.info("ask_model alias=%s served=%s in=%s out=%s ms=%s", alias, result.served_model,
             result.input_tokens, result.output_tokens, latency_ms)
    return result


@mcp.tool(
    title="List model profiles",
    annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                                open_world_hint=False),
)
def list_profiles() -> ProfileList:
    """List the profiles that ask_model accepts and the Azure AI Gateway alias behind each one.
    Use it when the user asks which models or profiles are available."""
    return ProfileList(profiles=[Profile(name=n, alias=a, about=t) for n, (a, t) in PROFILES.items()])


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


class ApiKeyMiddleware:
    """Pure ASGI middleware: requests to /mcp need a valid x-api-key header. Streaming responses are untouched."""

    def __init__(self, app, keys: list[bytes], header: bytes = b"x-api-key") -> None:
        self.app, self.keys, self.header = app, keys, header

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            supplied = dict(scope["headers"]).get(self.header, b"")
            if not any(hmac.compare_digest(supplied, key) for key in self.keys):
                await JSONResponse({"error": "invalid or missing API key"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(app: Starlette) -> AsyncIterator[None]:
    async with mcp.session_manager.run():  # required when the MCP app is mounted inside another app
        yield
    if _http is not None:
        await _http.aclose()
    if _credential is not None:
        await _credential.close()


app = Starlette(
    routes=[Mount("/", app=mcp.streamable_http_app(
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=ALLOWED_HOSTS, allowed_origins=ALLOWED_ORIGINS),
    ))],
    middleware=[Middleware(ApiKeyMiddleware, keys=API_KEYS)],
    lifespan=lifespan,
)
