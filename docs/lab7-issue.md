## Add a `describe_dataset` tool to sales-db-mcp

**Why**: makers and users ask "what does revenue_idr mean?". Copilot Studio should answer from the catalog
instead of guessing.

**Contract**
- Input: `name` (string, required): one of the view names returned by `list_datasets`.
- Output: `name`, `description`, `columns` = list of `{name, meaning}` taken from `catalog.yaml`.
- Unknown name: `ToolError` that lists the valid names.
- Annotations: read-only, not destructive, idempotent, closed world.

**Acceptance criteria**
- [ ] `tests/test_contract.py` passes (flat input, descriptions, annotations)
- [ ] Unit tests for a known view and for an unknown name, using the in-memory `mcp.Client`
- [ ] No database access in this tool
- [ ] README tools table and `docs/scenario-b-contract.md` updated

Use the `mcp-builder` custom agent.
