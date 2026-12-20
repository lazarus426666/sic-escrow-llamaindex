from sic_llamaindex.guards import ALL_KNOWN_TOOLS, GuardError, check_call, redact


def test_read_only_allowed_with_writes_off(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    check_call("sic_config", {})


def test_mutating_blocked_when_writes_unset(monkeypatch):
    monkeypatch.delenv("SIC_MCP_ALLOW_WRITES", raising=False)
    try:
        check_call("sic_claim", {})
    except GuardError as exc:
        assert exc.tool_name == "sic_claim"
        assert "mutating tool blocked" in exc.reason
    else:
        raise AssertionError("expected GuardError")


def test_mutating_allowed_when_true(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    check_call("sic_claim", {})


def test_amount_cap(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    monkeypatch.delenv("SIC_MCP_MAX_TASK_USDC", raising=False)
    try:
        check_call("sic_submit", {"amount": 6_000_000})
    except GuardError:
        pass
    else:
        raise AssertionError("expected GuardError")
    check_call("sic_submit", {"amount": 4_000_000})


def test_unknown_tool():
    try:
        check_call("nope", {})
    except GuardError as exc:
        assert exc.tool_name == "nope"
    else:
        raise AssertionError("expected GuardError")


def test_redact_and_tool_count():
    s = "a" * 64 + " and " + "b" * 40
    out = redact(s)
    assert "[REDACTED]" in out
    assert "b" * 40 in out
    assert len(ALL_KNOWN_TOOLS) == 15


import sic_llamaindex.tools as tools


def test_real_session_factory_passes_current_environment(monkeypatch):
    captured = {}

    class DummySession:
        async def initialize(self):
            return None

    class DummyCM:
        async def __aenter__(self):
            return object(), object()

    class DummyClientSession:
        def __init__(self, read, write):
            captured["client_session_args"] = (read, write)

        async def initialize(self):
            captured["initialized"] = True

    class DummyParams:
        def __init__(self, command, args, env):
            captured["command"] = command
            captured["args"] = args
            captured["env"] = env

    def dummy_stdio_client(params):
        captured["params"] = params
        return DummyCM()

    monkeypatch.setenv("SIC_RPC_URL", "https://example-rpc.invalid")
    monkeypatch.setenv("SIC_ESCROW_ADDRESS", "0x1111111111111111111111111111111111111111")
    monkeypatch.setenv("SIC_USDC_ADDRESS", "0x2222222222222222222222222222222222222222")
    monkeypatch.setenv("SIC_MAINNET", "true")
    monkeypatch.setattr(tools, "_MCP_CMD", ["dummy-cmd", "--flag"])

    import sys
    import types

    mcp_mod = types.ModuleType("mcp")
    mcp_mod.ClientSession = DummyClientSession
    mcp_mod.StdioServerParameters = DummyParams
    stdio_mod = types.ModuleType("mcp.client.stdio")
    stdio_mod.stdio_client = dummy_stdio_client

    monkeypatch.setitem(sys.modules, "mcp", mcp_mod)
    monkeypatch.setitem(sys.modules, "mcp.client", types.ModuleType("mcp.client"))
    monkeypatch.setitem(sys.modules, "mcp.client.stdio", stdio_mod)

    import asyncio
    asyncio.run(tools._real_session_factory())

    assert captured["command"] == "dummy-cmd"
    assert captured["args"] == ["--flag"]
    assert captured["env"]["SIC_RPC_URL"] == "https://example-rpc.invalid"
    assert captured["env"]["SIC_ESCROW_ADDRESS"] == "0x1111111111111111111111111111111111111111"
    assert captured["env"]["SIC_USDC_ADDRESS"] == "0x2222222222222222222222222222222222222222"
    assert captured["env"]["SIC_MAINNET"] == "true"
    assert captured["initialized"] is True
