from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from typing import Any, Awaitable, Callable, Coroutine

from sic_llamaindex.guards import check_call

try:
    from llama_index.core.tools import FunctionTool  # type: ignore[import]
except ImportError:  # pragma: no cover
    class FunctionTool:  # type: ignore[no-redef]
        def __init__(self, fn: Callable, async_fn: Callable | None = None, name: str = "", description: str = "", **_kw: Any) -> None:
            self.fn = fn
            self.async_fn = async_fn
            self.metadata = type("Meta", (), {"name": name, "description": description})()

        @classmethod
        def from_defaults(
            cls,
            fn: Callable,
            async_fn: Callable | None = None,
            name: str = "",
            description: str = "",
            **kwargs: Any,
        ):
            return cls(fn=fn, async_fn=async_fn, name=name, description=description, **kwargs)


_MCP_CMD = ["npx", "-y", "sic-escrow-mcp"]
SessionFactory = Callable[[], Coroutine[Any, Any, Any]]


async def _real_session_factory():
    from mcp import ClientSession, StdioServerParameters  # type: ignore[import]
    from mcp.client.stdio import stdio_client  # type: ignore[import]

    params = StdioServerParameters(command=_MCP_CMD[0], args=_MCP_CMD[1:], env={**os.environ})
    cm = stdio_client(params)
    read, write = await cm.__aenter__()
    session = ClientSession(read, write)
    await session.initialize()
    return session


def _run_guarded_call(tool_name: str, session: Any, kwargs: dict[str, Any]) -> Awaitable[Any]:
    check_call(tool_name, kwargs)
    return session.call_tool(tool_name, kwargs)


async def _call_tool_async(tool_name: str, session: Any, kwargs: dict[str, Any]) -> str:
    result = await _run_guarded_call(tool_name, session, kwargs)
    return _stringify_result(result)


def _call_tool_sync(tool_name: str, session: Any, kwargs: dict[str, Any]) -> str:
    coro = _call_tool_async(tool_name, session, kwargs)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(asyncio.run, coro)
        return future.result()


def _stringify_result(result: Any) -> str:
    content = getattr(result, "content", None)
    if isinstance(content, list):
        parts = []
        for item in content:
            text = getattr(item, "text", None)
            parts.append(text if text is not None else str(item))
        return "\n".join(parts)
    return str(result)


def _make_sync_tool_fn(tool_name: str, session: Any) -> Callable[..., str]:
    def _tool_fn(**kwargs: Any) -> str:
        return _call_tool_sync(tool_name, session, kwargs)

    return _tool_fn


def _make_async_tool_fn(tool_name: str, session: Any) -> Callable[..., Awaitable[str]]:
    async def _tool_fn(**kwargs: Any) -> str:
        return await _call_tool_async(tool_name, session, kwargs)

    return _tool_fn


async def build_sic_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    session = await (session_factory() if session_factory else _real_session_factory())
    result = await session.list_tools()
    return [
        FunctionTool.from_defaults(
            fn=_make_sync_tool_fn(t.name, session),
            async_fn=_make_async_tool_fn(t.name, session),
            name=t.name,
            description=t.description or t.name,
        )
        for t in result.tools
    ]


async def build_sic_async_tools(session_factory: SessionFactory | None = None) -> list[FunctionTool]:
    session = await (session_factory() if session_factory else _real_session_factory())
    result = await session.list_tools()
    return [
        FunctionTool.from_defaults(
            fn=_make_sync_tool_fn(t.name, session),
            async_fn=_make_async_tool_fn(t.name, session),
            name=t.name,
            description=t.description or t.name,
        )
        for t in result.tools
    ]
