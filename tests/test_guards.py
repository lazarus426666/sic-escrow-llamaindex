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
