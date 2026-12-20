# sic-escrow-llamaindex

MIT-licensed LlamaIndex integration for the `sic-escrow-mcp` stdio MCP server.

## Install

```bash
pip install sic-escrow-llamaindex
```

If you are working from a clone today, editable install also works:

```bash
pip install -e .
```

Requires the `sic` CLI / `sic-escrow-mcp` stdio transport at runtime.

## Quick start

Public API:

```python
from sic_llamaindex import (
    build_sic_tools,
    build_sic_async_tools,
    build_sic_agent,
    GuardError,
    redact,
)
```

Tool factories:

```python
async def build_sic_tools(session_factory=None) -> list[FunctionTool]
async def build_sic_async_tools(session_factory=None) -> list[FunctionTool]
```

Both factories connect to the existing `sic-escrow-mcp` server over stdio and return 15 LlamaIndex `FunctionTool` wrappers, one per MCP tool. The wrappers expose sync and async callables.

```python
import asyncio
from sic_llamaindex import build_sic_async_tools

async def main():
    tools = await build_sic_async_tools()
    print([tool.metadata.name for tool in tools])

asyncio.run(main())
```

The default transport launches the MCP server via stdio:

- CLI: `sic`
- MCP command used by the library: `npx -y sic-escrow-mcp`

## Safety model

Guards are configured by environment variables, not function kwargs.

- Unknown tools are denied. Only the 15 known `sic-escrow-mcp` tool names are permitted.
- Mutating tools are denied unless `SIC_MCP_ALLOW_WRITES=true`.
- Task amount caps are enforced via `SIC_MCP_MAX_TASK_USDC` with default `5.0`.
- `GuardError(tool_name, reason)` is raised on rejection.
- `redact()` masks raw 64-hex private keys as `[REDACTED]`.
- Amounts are passed on the wire in base units: `1 USDC = 1000000`.

Environment variables used by the integration:

| Variable | Default | Meaning |
|---|---:|---|
| `SIC_MCP_ALLOW_WRITES` | `false` | Enables mutating tools when set to `true` |
| `SIC_MCP_MAX_TASK_USDC` | `5.0` | Maximum allowed task amount in USDC before guard rejection |
| `SIC_PRIVATE_KEY` | — | Required for write operations that sign transactions |
| `SIC_MAINNET` | `false` | Set `SIC_MAINNET=true` to target chain `8453` |

Writes require both `SIC_PRIVATE_KEY` and `SIC_MCP_ALLOW_WRITES=true`.

## Included tool wrappers

Read-only tools:

- `sic_config`
- `sic_quote`
- `sic_list_tasks`
- `sic_read_task`
- `sic_preview_resolve`

Mutating tools:

- `sic_post_task`
- `sic_assign_worker`
- `sic_claim`
- `sic_submit`
- `sic_accept`
- `sic_finalize`
- `sic_dispute`
- `sic_resolve`
- `sic_refund`
- `sic_cancel`

## Demo

Run the offline demo:

```bash
python examples/two_agent_demo.py
```

The demo exercises the planner -> claim -> submit -> accept -> finalize flow, then shows a write-gate denial, a default 5 USDC cap denial at `6000000` base units, and key redaction. It exits with code `0`.

## Tests

Offline tests use the in-memory fake session and pass with:

```bash
.venv/bin/python -m pytest -q
```

Expected result:

```text
8 passed
```

## License

MIT
