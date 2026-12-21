"""Role-scoped least-privilege tool builders for sic-escrow.

Each builder wraps the existing ``build_sic_tools`` factory and filters the
result to a fixed allowlist for a specific actor:

* poster: read-only tools plus posting, assigning, acceptance, finalize,
  dispute, refund, and cancel actions.
* worker: read-only tools plus claim and submit actions.
* arbiter: read-only tools plus dispute resolution.
* observer: read-only tools only.

Unknown tool names are never added here; the builders only expose names from
this package's 15-tool allowlist.
"""

from __future__ import annotations

from typing import Final

from .tools import FunctionTool, SessionFactory, build_sic_tools

READ_ONLY_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "sic_config",
        "sic_quote",
        "sic_list_tasks",
        "sic_read_task",
        "sic_preview_resolve",
    }
)

POSTER_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    READ_ONLY_TOOL_NAMES
    | {
        "sic_post_task",
        "sic_assign_worker",
        "sic_accept",
        "sic_finalize",
        "sic_dispute",
        "sic_refund",
        "sic_cancel",
    }
)

WORKER_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    READ_ONLY_TOOL_NAMES | {"sic_claim", "sic_submit"}
)

ARBITER_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    READ_ONLY_TOOL_NAMES | {"sic_resolve"}
)

OBSERVER_TOOL_NAMES: Final[frozenset[str]] = READ_ONLY_TOOL_NAMES

ROLE_TOOL_ALLOWLISTS: Final[dict[str, frozenset[str]]] = {
    "poster": POSTER_TOOL_NAMES,
    "worker": WORKER_TOOL_NAMES,
    "arbiter": ARBITER_TOOL_NAMES,
    "observer": OBSERVER_TOOL_NAMES,
}


async def _filter_tools(allowed_names: frozenset[str], session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    tools = await build_sic_tools(session_factory=session_factory)
    return [tool for tool in tools if tool.metadata.name in allowed_names]


async def poster_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    return await _filter_tools(POSTER_TOOL_NAMES, session_factory=session_factory)


async def worker_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    return await _filter_tools(WORKER_TOOL_NAMES, session_factory=session_factory)


async def arbiter_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    return await _filter_tools(ARBITER_TOOL_NAMES, session_factory=session_factory)


async def observer_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    return await _filter_tools(OBSERVER_TOOL_NAMES, session_factory=session_factory)


__all__ = [
    "READ_ONLY_TOOL_NAMES",
    "POSTER_TOOL_NAMES",
    "WORKER_TOOL_NAMES",
    "ARBITER_TOOL_NAMES",
    "OBSERVER_TOOL_NAMES",
    "ROLE_TOOL_ALLOWLISTS",
    "poster_tools",
    "worker_tools",
    "arbiter_tools",
    "observer_tools",
]
