from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sic_llamaindex.guards import GuardError, redact
from sic_llamaindex.testing import make_session
from sic_llamaindex.tools import build_sic_async_tools


async def main() -> None:
    print("== two-agent lifecycle demo ==")
    os.environ["SIC_MCP_ALLOW_WRITES"] = "true"
    os.environ.pop("SIC_MCP_MAX_TASK_USDC", None)

    tools = await build_sic_async_tools(session_factory=make_session)
    lookup = {t.metadata.name: t for t in tools}

    lifecycle = [
        ("planner", "sic_post_task", {}),
        ("worker", "sic_claim", {}),
        ("worker", "sic_submit", {"amount": 4_000_000}),
        ("planner", "sic_accept", {}),
        ("planner", "sic_finalize", {}),
    ]
    for agent, name, payload in lifecycle:
        print(f"{agent} -> {name} -> {await lookup[name].async_fn(**payload)}")

    print("== guard demo: write gate denial ==")
    os.environ.pop("SIC_MCP_ALLOW_WRITES", None)
    try:
        await lookup["sic_claim"].async_fn()
    except GuardError as exc:
        print(exc)

    print("== guard demo: 5 USDC cap denial ==")
    os.environ["SIC_MCP_ALLOW_WRITES"] = "true"
    os.environ.pop("SIC_MCP_MAX_TASK_USDC", None)
    try:
        await lookup["sic_submit"].async_fn(amount=6_000_000)
    except GuardError as exc:
        print(exc)

    print("== redaction demo ==")
    secret = "a" * 64
    print(redact(f"private_key={secret}"))


if __name__ == "__main__":
    asyncio.run(main())
