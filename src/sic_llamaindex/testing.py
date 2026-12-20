"""In-memory fake MCP session helpers for offline tests and demos."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FakeTool:
    name: str
    description: str
    inputSchema: dict


@dataclass
class FakeContent:
    text: str


@dataclass
class FakeResult:
    content: list[FakeContent]


_TOOL_NAMES = [
    "sic_config",
    "sic_quote",
    "sic_list_tasks",
    "sic_read_task",
    "sic_preview_resolve",
    "sic_post_task",
    "sic_assign_worker",
    "sic_claim",
    "sic_submit",
    "sic_accept",
    "sic_finalize",
    "sic_dispute",
    "sic_resolve",
    "sic_refund",
    "sic_cancel",
]


class FakeSicSession:
    async def list_tools(self):
        return type(
            "ListToolsResult",
            (),
            {
                "tools": [
                    FakeTool(name=n, description=f"{n} description", inputSchema={"type": "object", "properties": {}})
                    for n in _TOOL_NAMES
                ]
            },
        )()

    async def call_tool(self, name, arguments):
        return FakeResult([FakeContent(text=f"{name}:{arguments}")])


async def make_session():
    return FakeSicSession()


__all__ = ["FakeTool", "FakeContent", "FakeResult", "FakeSicSession", "make_session"]
