import pytest

from sic_llamaindex.guards import GuardError
from sic_llamaindex.testing import make_session
from sic_llamaindex.tools import build_sic_tools


@pytest.mark.asyncio
async def test_build_maps_15_tools():
    tools = await build_sic_tools(session_factory=make_session)
    assert len(tools) == 15
    names = [t.metadata.name for t in tools]
    assert len(set(names)) == 15


@pytest.mark.asyncio
async def test_mutating_call_blocked_with_writes_off(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    tools = await build_sic_tools(session_factory=make_session)
    tool = next(t for t in tools if t.metadata.name == "sic_claim")
    with pytest.raises(GuardError) as excinfo:
        tool.fn()
    assert "mutating tool blocked" in str(excinfo.value)
