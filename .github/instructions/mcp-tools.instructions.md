---
applyTo: "servers/**/*.py"
---
When you add or change an MCP tool:
1. Start from the contract in docs/ and write the tests first (tests/test_server.py, tests/test_contract.py).
2. Keep the tool function thin: validate input, call one helper, map the result to the output model.
3. Use `raise ToolError(...)` for errors the model can correct. Unexpected exceptions become generic tool errors and
   the SDK hides their details from the model, which is what you want.
4. Update the tools table in README.md (name, purpose, inputs, read-only or not).
