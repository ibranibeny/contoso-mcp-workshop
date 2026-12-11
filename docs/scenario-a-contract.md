# Scenario A contract: llm-gateway-mcp

`servers/llm-gateway-mcp/src/llm_gateway_mcp/server.py` gives Copilot Studio governed access to models through
Azure AI Gateway. The tests in `servers/llm-gateway-mcp/tests/` enforce this document.

```
Copilot Studio --(x-api-key)--> llm-gateway-mcp --(managed identity token)--> Azure AI Gateway alias
   balanced / quality / cost -> Foundry model router deployments (GPT-6 and Grok subset)
   private                   -> separate Qwen deployment (Qwen isn't in the model router pool)
```

## Module interface (the tests import these names)
| Name | Kind | Contract |
|---|---|---|
| `mcp` | `MCPServer` | Name `contoso-llm-gateway`, version `1.0.0`, tools `ask_model` and `list_profiles` only |
| `app` | Starlette app | `streamable_http_app(json_response=True, stateless_http=True, transport_security=...)` mounted at `/`, API-key middleware, lifespan that runs `mcp.session_manager.run()` |
| `PROFILES` | `dict[str, tuple[str, str]]` | profile -> (gateway alias, description): balanced -> `router-balanced`, quality -> `router-quality`, cost -> `router-cost`, private -> `qwen` |
| `gateway_chat(alias, messages, max_tokens)` | async | POST `{AIGW_BASE}/models/openai/v1/chat/completions` with `Authorization: Bearer <token>` and body `{"model": alias, "messages": ...}` plus `max_tokens` for `qwen` or `max_completion_tokens` otherwise. Returns `(json_body, x-ms-served-model header or "")` |
| `billable_output_tokens(usage)` | function | `completion_tokens + max(0, total_tokens - prompt_tokens - completion_tokens)`; missing fields count as 0 |
| `set_http_client(client)` | function | Replaces the `httpx.AsyncClient` used by `gateway_chat` (tests pass `httpx.MockTransport`); `None` resets it |

## Tools
### `ask_model` (title "Ask a governed model")
Inputs (flat, every property described):
| Name | Type | Rules |
|---|---|---|
| `task` | string | required, 3-2000 characters |
| `content` | string | default `""`, at most 60000 characters |
| `profile` | string | `balanced` (default), `quality`, `cost`, `private` |
| `max_output_tokens` | integer | 256-8000, default 2000 (`ge`/`le`, never `gt`/`lt`) |

Output (`structuredContent`): `answer` (at most 12000 characters), `profile`, `alias`, `served_model` (header first,
then the response's `model` field), `input_tokens`, `output_tokens` (billable), `latency_ms`.
Annotations: read-only, not destructive, not idempotent, closed world.

### `list_profiles` (title "List model profiles")
No inputs. Output: `profiles` = list of `{name, alias, about}`. Annotations: read-only, idempotent.

## Errors (raise `ToolError` with these meanings)
| Gateway result | Message to the model |
|---|---|
| `AIGW_BASE` not set | the gateway isn't configured; tell the administrator |
| timeout | the model took too long; try a shorter task or the cost profile |
| HTTP 429 | the gateway token limit was reached (the words "token limit" must appear); wait a minute |
| HTTP 401/403 | the gateway refused the server's identity; tell the administrator |
| other 4xx/5xx | the gateway returned HTTP n; try again or choose another profile |

## HTTP behavior
- `/mcp` requires header `x-api-key` matching one of `MCP_API_KEYS` (compare with `hmac.compare_digest`), else 401.
- `/health` (GET) answers `{"status": "ok"}` without a key (`@mcp.custom_route`).
- Allowed `Host` values come from `MCP_ALLOWED_HOSTS` (`TransportSecuritySettings`); others get 421.

## Settings (environment variables)
| Variable | Required | Meaning |
|---|---|---|
| `MCP_API_KEYS` | yes | comma-separated keys; two keys allow rotation |
| `MCP_ALLOWED_HOSTS` | yes | comma-separated Host values, e.g. `ca-llm-mcp.<env-domain>` |
| `MCP_ALLOWED_ORIGINS` | no | browser origins, normally empty |
| `AIGW_BASE` | yes in Azure | `https://<gateway-host>/default` |
| `AIGW_SCOPE` | no | token scope, default `https://ai.gateway.azure.com/.default` |
| `AZURE_CLIENT_ID` | in Azure | client ID of the user-assigned managed identity |
| `AIGW_TEST_TOKEN` | tests only | static bearer token for the fake gateway; never set in Azure |
| `UPSTREAM_TIMEOUT_S` | no | default 90 (Copilot Studio's Copilot harness allows 120 s per tool call) |
| `LOG_LEVEL` | no | default INFO |

## Logging
Log alias, served model, token counts and latency. Never log prompts, content or answers.
