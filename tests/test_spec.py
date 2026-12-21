import inspect

import pytest

from sic_llamaindex.roles import ROLE_TOOL_ALLOWLISTS
from sic_llamaindex.spec import SicToolSpec
from sic_llamaindex.testing import make_session


@pytest.mark.parametrize("role", sorted(ROLE_TOOL_ALLOWLISTS))
def test_spec_functions_match_role_allowlists(role):
    spec = SicToolSpec(role=role, session_factory=make_session)
    assert set(spec.spec_functions) == set(ROLE_TOOL_ALLOWLISTS[role])


def test_unknown_role_raises_value_error():
    with pytest.raises(ValueError) as excinfo:
        SicToolSpec(role="invalid")
    message = str(excinfo.value)
    assert "Unknown role 'invalid'" in message
    for role in sorted(ROLE_TOOL_ALLOWLISTS):
        assert role in message


def test_to_tool_list_is_synchronous():
    assert inspect.iscoroutinefunction(SicToolSpec.to_tool_list) is False


def test_to_tool_list_only_contains_role_tools():
    spec = SicToolSpec(role="worker", session_factory=make_session)
    tools = spec.to_tool_list()
    assert isinstance(tools, list)
    assert {tool.metadata.name for tool in tools} == set(ROLE_TOOL_ALLOWLISTS["worker"])


@pytest.mark.asyncio
async def test_to_tool_list_async_matches_sync_names():
    spec = SicToolSpec(role="worker", session_factory=make_session)
    sync_tools = spec.to_tool_list()
    async_tools = await spec.to_tool_list_async()
    assert {tool.metadata.name for tool in async_tools} == {tool.metadata.name for tool in sync_tools}


@pytest.mark.asyncio
async def test_to_tool_list_inside_running_loop_returns_plain_list():
    spec = SicToolSpec(role="observer", session_factory=make_session)
    tools = spec.to_tool_list()
    assert isinstance(tools, list)
    assert {tool.metadata.name for tool in tools} == set(ROLE_TOOL_ALLOWLISTS["observer"])


@pytest.mark.asyncio
async def test_default_read_only_role_exposes_no_write_tools():
    spec = SicToolSpec(session_factory=make_session)
    names = set(spec.spec_functions)
    assert names == set(ROLE_TOOL_ALLOWLISTS["observer"])
    assert "sic_post_task" not in names
    assert "sic_accept" not in names


@pytest.mark.asyncio
async def test_spec_delegates_through_session_factory():
    spec = SicToolSpec(role="observer", session_factory=make_session)
    result = await spec.sic_read_task(taskId="123")
    assert result == "sic_read_task:{'taskId': '123'}"
