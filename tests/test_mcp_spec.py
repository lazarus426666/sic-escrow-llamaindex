import asyncio
import json
import sys
from pathlib import Path

import pytest

from sic_llamaindex.guards import READ_ONLY_TOOLS
from sic_llamaindex.roles import ROLE_TOOL_ALLOWLISTS
from sic_llamaindex.mcp_spec import SicMcpToolSpec


SERVER = Path(__file__).with_name("fake_mcp_server.py")


def _python_bin() -> str:
    venv_python = Path(".venv/bin/python")
    if venv_python.exists():
        return str(venv_python)
    return sys.executable


def _command():
    return [_python_bin(), str(SERVER)]


def test_no_subprocess_spawned_at_construction():
    spec = SicMcpToolSpec(command=_command())
    try:
        assert spec._proc is None
        assert spec._session_started is False
        assert spec.spec_functions == sorted(ROLE_TOOL_ALLOWLISTS["observer"])
    finally:
        spec.close()


@pytest.mark.parametrize("role", sorted(ROLE_TOOL_ALLOWLISTS))
def test_role_scoping_read_only_default(role):
    spec = SicMcpToolSpec(role=role, command=_command())
    try:
        assert set(spec.spec_functions) == set(ROLE_TOOL_ALLOWLISTS[role] & READ_ONLY_TOOLS)
        assert set(spec.skipped_write_tools) == set(ROLE_TOOL_ALLOWLISTS[role] - READ_ONLY_TOOLS)
    finally:
        spec.close()


def test_unknown_role_raises_value_error():
    with pytest.raises(ValueError) as excinfo:
        SicMcpToolSpec(role="invalid", command=_command())
    message = str(excinfo.value)
    assert "Unknown role 'invalid'" in message
    for role in sorted(ROLE_TOOL_ALLOWLISTS):
        assert role in message


def test_write_tools_included_when_enabled(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    spec = SicMcpToolSpec(role="poster", command=_command())
    try:
        assert set(spec.spec_functions) == set(ROLE_TOOL_ALLOWLISTS["poster"])
        assert spec.skipped_write_tools == []
    finally:
        spec.close()


def test_private_key_stripped_in_read_only_mode(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0x" + "1" * 64)
    spec = SicMcpToolSpec(command=_command())
    try:
        result = asyncio.run(spec.sic_config())
        payload = json.loads(result)
        assert payload["private_key_present"] is False
    finally:
        spec.close()


def test_max_task_usdc_forwarded(monkeypatch):
    monkeypatch.setenv("SIC_MCP_MAX_TASK_USDC", "7.5")
    spec = SicMcpToolSpec(command=_command())
    try:
        result = asyncio.run(spec.sic_quote(amountUsdc="1.0"))
        payload = json.loads(result)
        assert payload["max_task_usdc"] == "7.5"
    finally:
        spec.close()


def test_tools_call_round_trip(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    spec = SicMcpToolSpec(role="worker", command=_command())
    try:
        tools = spec.to_tool_list()
        names = {tool.metadata.name for tool in tools}
        assert names == set(ROLE_TOOL_ALLOWLISTS["worker"])
        submit = next(tool for tool in tools if tool.metadata.name == "sic_submit")
        payload = json.loads(submit.fn(taskId="123", result="done"))
        assert payload["tool"] == "sic_submit"
        assert payload["arguments"] == {"taskId": "123", "result": "done"}
    finally:
        spec.close()


@pytest.mark.asyncio
async def test_to_tool_list_inside_running_loop_returns_plain_list():
    spec = SicMcpToolSpec(command=_command())
    try:
        tools = spec.to_tool_list()
        assert isinstance(tools, list)
        assert {tool.metadata.name for tool in tools} == set(ROLE_TOOL_ALLOWLISTS["observer"])
        assert spec._proc is None
    finally:
        spec.close()
