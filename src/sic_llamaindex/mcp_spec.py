from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import inspect
import json
import os
import subprocess
import threading
from typing import Any, Callable, Sequence

from .guards import MUTATING_TOOLS, READ_ONLY_TOOLS
from .roles import ROLE_TOOL_ALLOWLISTS
from .tools import FunctionTool

try:
    from llama_index.core.tools import BaseToolSpec  # type: ignore[import]
except ImportError:  # pragma: no cover
    class BaseToolSpec:  # type: ignore[no-redef]
        spec_functions: list[str]


_DEFAULT_COMMAND = ["npx", "-y", "sic-escrow-mcp"]
_DEFAULT_ROLE = "observer"
_VALID_ROLES = tuple(sorted(ROLE_TOOL_ALLOWLISTS))
_JSONRPC = "2.0"


def _validate_role(role: str) -> str:
    if role not in ROLE_TOOL_ALLOWLISTS:
        valid_roles = ", ".join(_VALID_ROLES)
        raise ValueError(f"Unknown role '{role}'. Valid roles: {valid_roles}")
    return role


class SicMcpToolSpec(BaseToolSpec):
    def __init__(
        self,
        role: str = _DEFAULT_ROLE,
        command: Sequence[str] | None = None,
        env: dict[str, str] | None = None,
        session_env: dict[str, str] | None = None,
    ) -> None:
        self.role = _validate_role(role)
        self.command = list(command or _DEFAULT_COMMAND)
        self.env = dict(env or {})
        self.session_env = dict(session_env or {})
        effective_env = self._effective_env()
        self._writes_allowed = self._writes_allowed_env(effective_env)
        allowed = set(ROLE_TOOL_ALLOWLISTS[self.role])
        self.skipped_write_tools = sorted(name for name in allowed if name in MUTATING_TOOLS and not self._writes_allowed)
        self.spec_functions = sorted(name for name in allowed if self._writes_allowed or name in READ_ONLY_TOOLS)
        self._tools_cache: list[FunctionTool] | None = None
        self._tools_by_name: dict[str, FunctionTool] = {}
        self._tools_lock = threading.Lock()
        self._async_build_lock: asyncio.Lock | None = None
        self._session_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._session_started = False
        self._request_id = 0
        for tool_name in self.spec_functions:
            setattr(self, tool_name, self._make_bound_tool(tool_name))

    def _effective_env(self) -> dict[str, str]:
        child_env = {**os.environ, **self.env, **self.session_env}
        if not self._writes_allowed_env(child_env):
            child_env.pop("SIC_PRIVATE_KEY", None)
        if "SIC_MCP_MAX_TASK_USDC" in child_env:
            child_env["SIC_MCP_MAX_TASK_USDC"] = str(child_env["SIC_MCP_MAX_TASK_USDC"])
        return child_env

    @staticmethod
    def _writes_allowed_env(env: dict[str, str]) -> bool:
        return str(env.get("SIC_MCP_ALLOW_WRITES", "")).strip().lower() == "true"

    def _get_async_build_lock(self) -> asyncio.Lock:
        if self._async_build_lock is None:
            self._async_build_lock = asyncio.Lock()
        return self._async_build_lock

    def _ensure_session(self) -> None:
        if self._session_started:
            return
        with self._session_lock:
            if self._session_started:
                return
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=self._effective_env(),
            )
            try:
                self._request(
                    "initialize",
                    {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "sic-llamaindex", "version": "0.1.0"},
                    },
                )
                self._request("tools/list", {})
            except Exception:
                self.close()
                raise
            self._session_started = True

    def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise RuntimeError("MCP session is not available")
        with self._request_lock:
            self._request_id += 1
            request_id = self._request_id
            payload: dict[str, Any] = {"jsonrpc": _JSONRPC, "id": request_id, "method": method}
            if params is not None:
                payload["params"] = params
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            while True:
                raw = proc.stdout.readline()
                if raw == "":
                    detail = ""
                    if proc.stderr is not None:
                        detail = (proc.stderr.read() or "").strip()
                    suffix = f": {detail}" if detail else ""
                    raise RuntimeError(f"MCP server exited while waiting for {method}{suffix}")
                msg = json.loads(raw)
                if msg.get("id") != request_id:
                    continue
                if "error" in msg:
                    raise RuntimeError(f"MCP {method} error: {msg['error']}")
                return msg["result"]

    @staticmethod
    def _result_text(result: dict[str, Any]) -> str:
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(parts)

    async def _call_tool_async(self, tool_name: str, kwargs: dict[str, Any]) -> str:
        self._ensure_session()
        result = await asyncio.to_thread(self._request, "tools/call", {"name": tool_name, "arguments": kwargs})
        return self._result_text(result)

    def _call_tool_sync(self, tool_name: str, kwargs: dict[str, Any]) -> str:
        coro = self._call_tool_async(tool_name, kwargs)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(asyncio.run, coro)
            return future.result()

    async def _build_role_tools(self) -> list[FunctionTool]:
        if self._tools_cache is not None:
            return self._tools_cache
        async with self._get_async_build_lock():
            if self._tools_cache is not None:
                return self._tools_cache
            tools = [
                FunctionTool.from_defaults(
                    fn=self._make_sync_tool_fn(tool_name),
                    async_fn=self._make_async_tool_fn(tool_name),
                    name=tool_name,
                    description=f"Invoke {tool_name} through sic-escrow-mcp over stdio.",
                )
                for tool_name in self.spec_functions
            ]
            self._tools_cache = tools
            self._tools_by_name = {tool.metadata.name: tool for tool in tools}
            return tools

    def _run_builder_sync(self) -> list[FunctionTool]:
        if self._tools_cache is not None:
            return self._tools_cache
        with self._tools_lock:
            if self._tools_cache is not None:
                return self._tools_cache
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(lambda: asyncio.run(self._build_role_tools()))
                return future.result()

    def _make_sync_tool_fn(self, tool_name: str) -> Callable[..., str]:
        def _tool_fn(**kwargs: Any) -> str:
            return self._call_tool_sync(tool_name, kwargs)

        return _tool_fn

    def _make_async_tool_fn(self, tool_name: str) -> Callable[..., Any]:
        async def _tool_fn(**kwargs: Any) -> str:
            return await self._call_tool_async(tool_name, kwargs)

        return _tool_fn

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

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        self._session_started = False
        if proc is None:
            return
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
            proc.wait(timeout=5)

    def __enter__(self) -> "SicMcpToolSpec":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
