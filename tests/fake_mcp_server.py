from __future__ import annotations

import json
import os
import sys

TOOL_NAMES = [
    "sic_accept",
    "sic_assign_worker",
    "sic_cancel",
    "sic_claim",
    "sic_config",
    "sic_dispute",
    "sic_finalize",
    "sic_list_tasks",
    "sic_post_task",
    "sic_preview_resolve",
    "sic_quote",
    "sic_read_task",
    "sic_refund",
    "sic_resolve",
    "sic_submit",
]


def respond(msg_id: int, result: dict) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()


for raw in sys.stdin:
    req = json.loads(raw)
    msg_id = req["id"]
    method = req["method"]
    params = req.get("params", {})
    if method == "initialize":
        respond(msg_id, {"serverInfo": {"name": "fake-sic-mcp", "version": "0.1.0"}})
    elif method == "tools/list":
        respond(msg_id, {"tools": [{"name": name, "description": f"fake {name}"} for name in TOOL_NAMES]})
    elif method == "tools/call":
        arguments = params.get("arguments", {})
        payload = {
            "tool": params.get("name"),
            "arguments": arguments,
            "private_key_present": "SIC_PRIVATE_KEY" in os.environ,
            "max_task_usdc": os.environ.get("SIC_MCP_MAX_TASK_USDC"),
            "allow_writes": os.environ.get("SIC_MCP_ALLOW_WRITES"),
        }
        respond(msg_id, {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}]})
