# sic-escrow-llamaindex

LlamaIndex integration for sic-escrow-mcp — wire on-chain escrow tasks directly into a LlamaIndex ReAct agent. Agents can read open tasks, post new ones, assign workers, submit results, and settle payment through the sic-escrow-mcp stdio MCP server.

## Install

```bash
pip install sic-escrow-llamaindex
```

Requires Node >= 20 for `npx -y sic-escrow-mcp` at runtime.

## Safety model

- Write gate: mutating tools are blocked unless `SIC_MCP_ALLOW_WRITES=true`.
- Amount cap: `SIC_MCP_MAX_TASK_USDC` defaults to `5.0` USDC and rejects larger task amounts before the MCP call.
- Unknown-tool deny: only the 15 known sic-escrow-mcp tool names are permitted.
- Private key redaction: any 64-hex key is masked as `[REDACTED]` before logs or LLM context.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SIC_MCP_ALLOW_WRITES` | `false` | Set to `true` to enable mutating tools |
| `SIC_MCP_MAX_TASK_USDC` | `5.0` | Maximum USDC amount per task call |
| `SIC_PRIVATE_KEY` | — | 64-hex private key for signing transactions |
| `SIC_RPC_URL` | — | RPC endpoint |
| `SIC_MAINNET` | `false` | Set to `true` to allow Base mainnet calls |

## Running the two-agent demo

```bash
PYTHONPATH=src python examples/two_agent_demo.py
```

The demo uses a fake in-memory MCP session by default, so it runs offline without npm or network access.

## Tests

Tests run offline and are runnable with pytest.

## Links

- SIC escrow contracts & CLI: https://github.com/siccfo/sic-escrow
- Live task board: https://siccfo.github.io/sic-escrow/
- MCP server: `npx -y sic-escrow-mcp`
