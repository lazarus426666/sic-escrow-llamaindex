# sic-escrow-llamaindex

![CI](https://github.com/lazarus426666/sic-escrow-llamaindex/actions/workflows/ci.yml/badge.svg)

MIT-licensed LlamaIndex integration for the `sic-escrow-mcp` stdio MCP server.

## Install

```bash
pip install https://github.com/lazarus426666/sic-escrow-llamaindex/releases/download/v0.1.0/sic_escrow_llamaindex-0.1.0-py3-none-any.whl
```

v0.1.0 is distributed as a GitHub Release wheel (not on PyPI yet). If you are working from a clone today, use an editable install:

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

Both factories connect to the existing `sic-escrow-mcp` server over stdio and return 15 LlamaIndex `FunctionTool` wrappers, one per upstream MCP tool. The wrappers expose sync and async callables.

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
- `redact()` is a local helper that masks any 64-hex-looking key material as `[REDACTED]`; unlike upstream's env-secret-specific redactor, it may also mask non-secret 32-byte hashes.
- Amounts are passed on the wire in base units: `1 USDC = 1000000`.

## Environment variables

| Variable | Read by | Default when unset | Purpose |
| --- | --- | --- | --- |
| `SIC_MCP_ALLOW_WRITES` | `src/sic_llamaindex/guards.py:126`, `src/sic_llamaindex/agent.py:137` | Write tools stay blocked; agent defaults to read-only mode | Enables mutating tool calls only when set to `true` |
| `SIC_MCP_MAX_TASK_USDC` | `src/sic_llamaindex/guards.py:117` | Uses `5.0` USDC | Caps task amounts checked by the guard |
| `SIC_MAINNET` | `examples/anvil_two_agent_demo.py:75`, `examples/mcp_two_agent_demo.py:67` | Non-local RPC URLs are refused | Allows non-local/mainnet RPC URLs in the demos when set to `true` |

The demo MCP client also passes these through to the external `sic-escrow-mcp` server; this package's own Python code does not read them:

| Variable | Default | Meaning |
| --- | --- | --- |
| `SIC_RPC_URL` | `https://mainnet.base.org` | RPC endpoint used by the upstream MCP server |
| `SIC_ESCROW_ADDRESS` | `0x6a156bb17046cb941b79ac7691b242163f98a472` | SIC escrow contract used by the upstream MCP server |
| `SIC_USDC_ADDRESS` | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` | USDC token used by the upstream MCP server |
| `SIC_PRIVATE_KEY` | — | Optional `0x` + 64-hex signer; required for write operations that sign transactions |

Writes require both `SIC_PRIVATE_KEY` and `SIC_MCP_ALLOW_WRITES=true`. No variable is required for the default dry-run path.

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

## Runnable demo (local Anvil, one command)

Requires Python 3.10+, Git, Foundry (`anvil`, `forge`, `cast`), and Node.js
with `npx`. The first run needs network access to download the pinned upstream
contracts, dependencies, and MCP server. No LLM API key is needed.

```bash
./scripts/run_anvil_demo.sh --execute
```

The runner uses local Anvil at `http://127.0.0.1:8545` (starts it if needed),
fetches the public `siccfo/sic-escrow` repo at a pinned commit, installs the
exact library revisions in `foundry.lock`, and deploys fresh contracts. It
runs the cast demo and the full `npx -y sic-escrow-mcp@0.1.1` flow, printing
post → claim → submit → accept and checking the exact USDC payout.

Use `--sic-repo PATH` to reuse a checkout of the pinned upstream commit;
missing libraries are installed, and existing ones must match the lockfile.
On NixOS, put a native `solc-0.8.26` (or `solc` reporting version `0.8.26`) on
`PATH`, or set `FOUNDRY_SOLC` to its absolute path. Run with `--help` for options.

- Real transcript: [`demo/anvil-real-run-2026-12-21.txt`](demo/anvil-real-run-2026-12-21.txt)
- MCP transcript: [`demo/anvil-mcp-run-2026-12-21.txt`](demo/anvil-mcp-run-2026-12-21.txt)
- Observed USDC deltas: poster `-1.000000`, worker `+0.995000`, treasury `+0.005000`, escrow `0.000000`
- Safety: dry-run by default; the runner only accepts a loopback RPC endpoint and uses Anvil test keys.

### Read-only Base mainnet smoke check

`examples/base_readonly_smoke.py` verifies the deployed escrow on Base mainnet
without signing or sending anything: it only issues `eth_chainId`,
`eth_blockNumber`, `eth_getCode` and `eth_call`, and refuses non-local RPC URLs
unless `SIC_MAINNET=true` is set (same gate as the demos). Exit codes: `0` all
checks pass, `2` mainnet gate refused, `3` a check failed.

    SIC_MAINNET=true python examples/base_readonly_smoke.py

It checks `chainId == 8453`, escrow bytecode present, `feeBps == 50`,
`usdc()` equals Base USDC, and decodes every task returned by `getTask(id)`
with `amount`, `status`, poster and worker. Captured output:
`demo/base-readonly-run-2026-12-21.txt` (block 73180686, nextTaskId 10,
9 tasks decoded, 5/5 checks PASS).

## Tests

Offline tests use the in-memory fake session and pass with:

```bash
.venv/bin/python -m pytest -q
```

A clean `python -m venv` + `pip install .` install also imports `sic_llamaindex` successfully.

What the suite covers:

- `tests/test_tools.py` — tool layer against the in-memory fake session, plus unknown-tool deny (15-tool allowlist), write gate `SIC_MCP_ALLOW_WRITES`, `SIC_MCP_MAX_TASK_USDC` cap, secret redaction.
- `tests/test_safety_gates.py` — dry-run is the default and spawns no subprocess, a non-local `--rpc-url` is refused unless `SIC_MAINNET=true`, printed private keys are redacted, and the MCP write gate env is built only on the `--execute` path.
- `tests/test_negative_paths.py` — self-accept refused, wrong-role calls refused (non-poster accept, non-worker submit, non-party dispute), dispute -> resolve at 0% / 50% / 100%, cancel before claim refunds the poster, refund after completion refused, double-accept / already-terminal task refused, unknown tool denied.
- `tests/test_roles.py` — least-privilege role-scoped tool builders.

## Role-scoped tools (least privilege)

`sic_llamaindex.roles` exposes `poster_tools()`, `worker_tools()`, `arbiter_tools()` and `observer_tools()`, which wrap the tool factory and filter it to a fixed allowlist per actor, so an agent is only handed the tools its role may call:

| Role | Tools |
| --- | --- |
| `poster` | read-only + `sic_post_task`, `sic_assign_worker`, `sic_accept`, `sic_finalize`, `sic_dispute`, `sic_refund`, `sic_cancel` (12) |
| `worker` | read-only + `sic_claim`, `sic_submit` (7) |
| `arbiter` | read-only + `sic_resolve` (6) |
| `observer` | read-only (5) |

Read-only = `sic_config`, `sic_quote`, `sic_list_tasks`, `sic_read_task`, `sic_preview_resolve`. The union of the four allowlists is the full 15-tool set; `ROLE_TOOL_ALLOWLISTS` exposes the mapping.

### BaseToolSpec usage

`SicToolSpec` exposes the same role-scoped tool sets as a LlamaIndex `BaseToolSpec`, so code that expects `spec.spec_functions`, `spec.to_tool_list()` or `spec.to_tool_list_async()` can use the SIC role filters directly:

```python
from sic_llamaindex import SicToolSpec

spec = SicToolSpec(role="poster")
print(spec.spec_functions)
tools = spec.to_tool_list()
print([tool.metadata.name for tool in tools])
# Async callers can use: await spec.to_tool_list_async()
```

### MCP stdio spec (`SicMcpToolSpec`)

`SicMcpToolSpec` is a second `BaseToolSpec` that routes every tool call through the published
`npx -y sic-escrow-mcp` MCP server over JSON-RPC stdio (`initialize` -> `tools/list` -> `tools/call`),
with the same role allowlists as `SicToolSpec`.

```python
from sic_llamaindex import SicMcpToolSpec

with SicMcpToolSpec(role="poster") as spec:      # no subprocess started until first tool call
    print(spec.spec_functions)                   # read-only tools only by default
    print(spec.skipped_write_tools)              # write tools withheld until writes are enabled
    tools = spec.to_tool_list()                  # sync + safe inside a running event loop
    print(tools[0].fn(taskId="1"))               # -> MCP tools/call text result
```

Safe by default: the MCP child process is spawned lazily on the first call and reused, `SIC_MCP_ALLOW_WRITES=true`
is required before any mutating tool is exported, `SIC_PRIVATE_KEY` is stripped from the child env while the
effective mode is read-only, and `SIC_MCP_MAX_TASK_USDC` is forwarded unchanged.

## Using the tools with a LlamaIndex agent

`SicToolSpec` and `SicMcpToolSpec` expose real LlamaIndex `BaseTool` objects through
`to_tool_list()` (or `await to_tool_list_async()` when you are already inside an event
loop), so the list can be handed to any LlamaIndex agent that accepts a tool list:

```python
from sic_llamaindex import SicToolSpec

spec = SicToolSpec(role="observer")          # read-only tool set by default
tools = spec.to_tool_list()                  # -> list[BaseTool], safe in async code

# Runtime-verified in a clean venv with python 3.12, llama-index-core 0.14.26, llama-index-workflows 2.26.1, and mcp 2.4.0: 15 tools built, 5 observer tools, no hang.
# from llama_index.core.agent.workflow import FunctionAgent
# from llama_index.core.llms import MockLLM
# agent = FunctionAgent(tools=tools, llm=MockLLM())
# response = await agent.run("list the open SIC tasks")
```

- `role` is one of `observer` (5 read-only tools), `worker` (7), `arbiter` (6) or
  `poster` (12); an unknown role raises `ValueError`.
- Building the tool list is offline and key-free: nothing spawns a subprocess, opens a
  socket, or prints a private key until a tool is actually called, and write tools stay
  withheld unless `SIC_MCP_ALLOW_WRITES=true`.
- The commented agent lines are documentation: the offline test suite does not import an
  LLM provider package and never needs an API key.

## Releasing to PyPI

- GitHub Actions publishes on `v*` tags and also supports manual `workflow_dispatch`.
- One-time PyPI setup: in the PyPI project, go to Publishing and add a GitHub Actions publisher.
- Owner/user: `lazarus426666`
- Repository: `sic-escrow-llamaindex`
- Workflow: `publish.yml`
- Environment: `pypi`
- Until Trusted Publishing is configured, install from the GitHub Release wheel URL shown above.

## License

MIT

### MCP stdio demo (calls `sic-escrow-mcp` directly)

The transcript above drives the contracts with `cast`. `examples/mcp_two_agent_demo.py` instead starts the real
MCP server (`npx -y sic-escrow-mcp`) and speaks MCP JSON-RPC over stdio: `initialize` -> `tools/list` ->
`sic_config`, `sic_quote`, `sic_post_task`, `sic_claim`, `sic_submit`, `sic_accept`. Needs Node/npm.
Dry-run by default; add `--execute` to write. Same safety rules (refuses non-local RPC unless `SIC_MAINNET=true`,
private keys redacted, exact balance deltas asserted).

```
PYTHONPATH=src python examples/mcp_two_agent_demo.py            # dry run
PYTHONPATH=src python examples/mcp_two_agent_demo.py --execute  # live on local Anvil
```

Transcript: [demo/anvil-mcp-run-2026-12-21.txt](demo/anvil-mcp-run-2026-12-21.txt)
