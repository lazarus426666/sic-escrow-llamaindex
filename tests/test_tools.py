import asyncio
import threading

import pytest

from sic_llamaindex.guards import GuardError
from sic_llamaindex.testing import make_session
from sic_llamaindex.tools import _SessionOwner, _StdioSessionHandle, build_sic_tools, close_sic_tools_session


@pytest.fixture(autouse=True)
def _close_real_session_handle():
    close_sic_tools_session()
    yield
    close_sic_tools_session()


def test_build_maps_15_tools():
    tools = asyncio.run(build_sic_tools(session_factory=make_session))
    assert len(tools) == 15
    names = [t.metadata.name for t in tools]
    assert len(set(names)) == 15


def test_mutating_call_blocked_with_writes_off(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    tools = asyncio.run(build_sic_tools(session_factory=make_session))
    tool = next(t for t in tools if t.metadata.name == "sic_claim")
    with pytest.raises(GuardError) as excinfo:
        tool.fn()
    assert "mutating tool blocked" in str(excinfo.value)


def test_build_with_fake_session_leaves_no_pending_tasks():
    async def _run():
        before = {task for task in asyncio.all_tasks() if task is not asyncio.current_task()}
        tools = await build_sic_tools(session_factory=make_session)
        after = {task for task in asyncio.all_tasks() if task is not asyncio.current_task()}
        assert tools
        assert after == before

    asyncio.run(_run())


def test_session_owner_closes_daemon_thread():
    owner = _SessionOwner(timeout_sec=1.0)
    owner.close()
    assert not owner._thread.is_alive()


def test_session_owner_times_out_promptly():
    owner = _SessionOwner(timeout_sec=1.0)

    async def _slow():
        await asyncio.sleep(3600)

    with pytest.raises(TimeoutError, match="Timed out waiting for MCP operation after 0.1s"):
        owner.run_sync(_slow(), timeout_sec=0.1)
    owner.close()


def test_stdio_handle_close_exits_transports():
    owner = _SessionOwner(timeout_sec=2.0)
    handle = object.__new__(_StdioSessionHandle)
    handle._lock = threading.Lock()
    handle._closed = False
    handle._session = None
    handle._timeout_sec = 2.0
    handle._owner = owner

    exited: list[str] = []

    class _FakeSessionCm:
        async def __aexit__(self, *args):
            exited.append("session")

    class _FakeStdioCm:
        async def __aexit__(self, *args):
            exited.append("stdio")

    handle._session_cm = _FakeSessionCm()
    handle._stdio_cm = _FakeStdioCm()

    handle.close()

    assert exited == ["session", "stdio"]
    assert not owner._thread.is_alive()


def test_session_owner_close_from_owner_thread():
    owner = _SessionOwner(timeout_sec=1.0)

    async def _inside():
        owner.close()
        return "ok"

    assert owner.run_sync(_inside(), timeout_sec=1.0) == "ok"
    owner._thread.join(timeout=3.0)
    assert not owner._thread.is_alive()


def test_close_remote_handles_partial_init():
    owner = _SessionOwner(timeout_sec=2.0)
    handle = object.__new__(_StdioSessionHandle)
    handle._lock = threading.Lock()
    handle._closed = False
    handle._session = None
    handle._timeout_sec = 2.0
    handle._owner = owner
    handle._session_cm = None

    exited: list[str] = []

    class _FakeStdioCm:
        async def __aexit__(self, *args):
            exited.append("stdio")

    handle._stdio_cm = _FakeStdioCm()

    handle.close()

    assert exited == ["stdio"]
