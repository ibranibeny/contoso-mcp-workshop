---
name: copilot-studio-mcp-contract
description: Checks that MCP tool schemas and results work in Microsoft Copilot Studio. Use it when you add or change an MCP tool, or when Copilot Studio hides a tool or calls it with the wrong arguments.
---
# Copilot Studio MCP contract

Run the contract test in the server you changed and fix every failure before you open a pull request:

```bash
cd servers/<server> && uv run pytest tests/test_contract.py -q
```

The test enforces:
- every input schema is a flat object and every property has exactly one `type`
- no `$ref`, `$defs`, `anyOf`, `oneOf` or `allOf` in input schemas
- no `exclusiveMinimum` or `exclusiveMaximum` (use `ge`/`le`)
- every tool description has at least 40 characters and every property has a description
- every tool has annotations

If Copilot Studio still hides or misuses a tool, compare it with the known issues on the Copilot Studio MCP
troubleshooting page (look it up with the microsoft-learn tools) and write the finding in the pull request.
