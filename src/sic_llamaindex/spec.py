from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import inspect
import threading
from typing import Any, Callable

from .roles import ROLE_TOOL_ALLOWLISTS
from .tools import FunctionTool, SessionFactory, build_sic_tools

try:
    from llama_index.core.tools import BaseToolSpec  # type: ignore[import]
except ImportError:  # pragma: no cover
    class BaseToolSpec:  # type: ignore[no-redef]
        spec_functions: list[str]


_DEFAULT_ROLE = "observer"
_VALID_ROLES = tuple(sorted(ROLE_TOOL_ALLOWLISTS))


def _validate_role(role: str) -> str:
    if role not in ROLE_TOOL_ALLOWLISTS:
        valid_roles = ", ".join(_VALID_ROLES)
        raise ValueError(f"Unknown role '{role}'. Valid roles: {valid_roles}")
    return role


class SicToolSpec(BaseToolSpec):
    def __init__(self, role: str = _DEFAULT_ROLE, session_factory: SessionFactory | None = None) -> None:
        self.role = _validate_role(role)
        self.session_factory = session_factory
        self.spec_functions = sorted(ROLE_TOOL_ALLOWLISTS[self.role])
        self._tools_cache: list[FunctionTool] | None = None
        self._tools_by_name: dict[str, FunctionTool] = {}
        self._tools_lock = threading.Lock()
        self._async_build_lock: asyncio.Lock | None = None
        for tool_name in self.spec_functions:
            setattr(self, tool_name, self._make_bound_tool(tool_name))

    def _get_async_build_lock(self) -> asyncio.Lock:
        if self._async_build_lock is None:
            self._async_build_lock = asyncio.Lock()
        return self._async_build_lock

    async def _build_role_tools(self) -> list[FunctionTool]:
        if self._tools_cache is not None:
            return self._tools_cache

        async with self._get_async_build_lock():
            if self._tools_cache is not None:
                return self._tools_cache

            tools = await build_sic_tools(session_factory=self.session_factory)
            allowed = set(ROLE_TOOL_ALLOWLISTS[self.role])
            filtered_tools = [tool for tool in tools if tool.metadata.name in allowed]
            self._tools_cache = filtered_tools
            self._tools_by_name = {tool.metadata.name: tool for tool in filtered_tools}
            return filtered_tools

    def _run_builder_sync(self) -> list[FunctionTool]:
        if self._tools_cache is not None:
            return self._tools_cache

        with self._tools_lock:
            if self._tools_cache is not None:
                return self._tools_cache

            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(lambda: asyncio.run(self._build_role_tools()))
                return future.result()

    def _make_bound_tool(self, tool_name: str) -> Callable[..., Any]:
        async def _tool(**kwargs: Any) -> str:
            tools = await self._build_role_tools()
            tool = self._tools_by_name.get(tool_name)
            if tool is None:
                tool = next(t for t in tools if t.metadata.name == tool_name)
            if tool.async_fn is not None:
                return await tool.async_fn(**kwargs)
            result = tool.fn(**kwargs)
            if inspect.isawaitable(result):
                return await result
            return result

        _tool.__name__ = tool_name
        _tool.__doc__ = f"Invoke {tool_name} through the configured SIC MCP session."
        return _tool

    def to_tool_list(self) -> list[FunctionTool]:
        return self._run_builder_sync()

    async def to_tool_list_async(self) -> list[FunctionTool]:
        return await self._build_role_tools()
