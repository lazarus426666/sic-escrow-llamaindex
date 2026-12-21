from __future__ import annotations

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import os
import threading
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
_MCP_REQUEST_TIMEOUT_SEC = 30.0
SessionFactory = Callable[[], Coroutine[Any, Any, Any]]


class _SessionOwner:
    def __init__(self, timeout_sec: float = _MCP_REQUEST_TIMEOUT_SEC) -> None:
        self._timeout_sec = timeout_sec
        self._loop_ready = threading.Event()
        self._close_lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=self._thread_main, name="sic-mcp-session-owner", daemon=True)
        self._thread.start()
        if not self._loop_ready.wait(timeout=self._timeout_sec):
            raise TimeoutError(f"Timed out starting MCP owner loop after {self._timeout_sec:.0f}s")
        if self._loop is None:
            raise RuntimeError("MCP owner loop failed to start")

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._loop_ready.set()
        try:
            loop.run_forever()
        finally:
            pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def run_sync(self, coro: Coroutine[Any, Any, Any], *, timeout_sec: float | None = None) -> Any:
        loop = self._loop
        if loop is None:
            if hasattr(coro, "close"):
                coro.close()
            raise RuntimeError("MCP owner loop is not available")
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        timeout = self._timeout_sec if timeout_sec is None else timeout_sec
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            future.cancel()
            raise TimeoutError(f"Timed out waiting for MCP operation after {timeout:.1f}s") from exc

    async def run_async(self, coro: Coroutine[Any, Any, Any], *, timeout_sec: float | None = None) -> Any:
        return await asyncio.to_thread(self.run_sync, coro, timeout_sec=timeout_sec)

    def close(self) -> None:
        if threading.current_thread() is self._thread:
            with self._close_lock:
                loop = self._loop
                if loop is None:
                    return
                self._loop = None
                loop.call_soon_threadsafe(loop.stop)
            return
        with self._close_lock:
            loop = self._loop
            if loop is None:
                return
            self._loop = None
            loop.call_soon_threadsafe(loop.stop)
        self._thread.join(timeout=self._timeout_sec)
        if self._thread.is_alive():
            raise TimeoutError(f"Timed out stopping MCP owner loop after {self._timeout_sec:.0f}s")


class _RealSessionHandle:
    def __init__(self, owner: _SessionOwner, timeout_sec: float = _MCP_REQUEST_TIMEOUT_SEC) -> None:
        self._owner = owner
        self._timeout_sec = timeout_sec
        self._lock = threading.Lock()
        self._closed = False

    async def list_tools(self) -> Any:
        return await self._owner.run_async(self._list_tools(), timeout_sec=self._timeout_sec)

    async def call_tool(self, tool_name: str, kwargs: dict[str, Any]) -> Any:
        return await self._owner.run_async(self._call_tool(tool_name, kwargs), timeout_sec=self._timeout_sec)

    async def _list_tools(self) -> Any:
        raise NotImplementedError

    async def _call_tool(self, tool_name: str, kwargs: dict[str, Any]) -> Any:
        raise NotImplementedError

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._owner.close()


class _StdioSessionHandle(_RealSessionHandle):
    def __init__(self, timeout_sec: float = _MCP_REQUEST_TIMEOUT_SEC) -> None:
        self._session_cm: Any = None
        self._stdio_cm: Any = None
        self._session: Any = None
        owner = _SessionOwner(timeout_sec=timeout_sec)
        super().__init__(owner=owner, timeout_sec=timeout_sec)
        try:
            owner.run_sync(self._start(), timeout_sec=timeout_sec)
        except BaseException:
            try:
                self.close()
            except Exception:
                pass
            raise

    async def _start(self) -> None:
        from mcp import ClientSession, StdioServerParameters  # type: ignore[import]
        from mcp.client.stdio import stdio_client  # type: ignore[import]

        params = StdioServerParameters(command=_MCP_CMD[0], args=_MCP_CMD[1:], env={**os.environ})
        self._stdio_cm = stdio_client(params)
        read, write = await asyncio.wait_for(self._stdio_cm.__aenter__(), timeout=self._timeout_sec)
        self._session_cm = ClientSession(read, write)
        session_enter = getattr(self._session_cm, "__aenter__", None)
        if session_enter is None:
            self._session = self._session_cm
        else:
            self._session = await asyncio.wait_for(session_enter(), timeout=self._timeout_sec)
        await asyncio.wait_for(self._session.initialize(), timeout=self._timeout_sec)

    async def _list_tools(self) -> Any:
        if self._session is None:
            raise RuntimeError("MCP session is not available")
        return await asyncio.wait_for(self._session.list_tools(), timeout=self._timeout_sec)

    async def _call_tool(self, tool_name: str, kwargs: dict[str, Any]) -> Any:
        if self._session is None:
            raise RuntimeError("MCP session is not available")
        return await asyncio.wait_for(self._session.call_tool(tool_name, kwargs), timeout=self._timeout_sec)

    def close(self) -> None:
        session_cm, self._session_cm = self._session_cm, None
        stdio_cm, self._stdio_cm = self._stdio_cm, None
        self._session = None
        if (session_cm is not None or stdio_cm is not None) and self._owner._loop is not None:
            try:
                self._owner.run_sync(self._close_remote(session_cm, stdio_cm), timeout_sec=self._timeout_sec)
            except Exception:
                pass
        super().close()

    async def _close_remote(self, session_cm: Any, stdio_cm: Any) -> None:
        if session_cm is not None:
            try:
                await session_cm.__aexit__(None, None, None)
            except Exception:
                pass
        if stdio_cm is not None:
            try:
                await stdio_cm.__aexit__(None, None, None)
            except Exception:
                pass


_REAL_SESSION_HANDLE: _StdioSessionHandle | None = None
_REAL_SESSION_LOCK = threading.Lock()


async def _real_session_factory():
    global _REAL_SESSION_HANDLE
    with _REAL_SESSION_LOCK:
        if _REAL_SESSION_HANDLE is None:
            _REAL_SESSION_HANDLE = _StdioSessionHandle()
        return _REAL_SESSION_HANDLE


def close_sic_tools_session() -> None:
    global _REAL_SESSION_HANDLE
    with _REAL_SESSION_LOCK:
        handle = _REAL_SESSION_HANDLE
        _REAL_SESSION_HANDLE = None
    if handle is not None:
        handle.close()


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
        future: Future[str] = executor.submit(asyncio.run, coro)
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
    return await build_sic_tools(session_factory=session_factory)
