import importlib.util
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
ANVIL_DEMO = ROOT / "examples" / "anvil_two_agent_demo.py"
MCP_DEMO = ROOT / "examples" / "mcp_two_agent_demo.py"


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def _run_script(path, monkeypatch, argv, env=None):
    monkeypatch.setattr(sys, "argv", [str(path), *argv])
    if env:
        for key, value in env.items():
            if value is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, value)
    module_name = f"test_module_{path.stem}"
    module = _load_module(path, module_name)
    if path == ANVIL_DEMO:
        args = module.parse_args()
        try:
            config = module.build_config(args)
            if not config.execute:
                module.print_plan(config)
                raise SystemExit(0)
            module.execute_demo(config)
        except module.DemoError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            raise SystemExit(1)
    else:
        try:
            raise SystemExit(module.main())
        except module.DemoError as exc:
            print(module.redact(str(exc)), file=sys.stderr)
            raise SystemExit(1)


def test_anvil_demo_dry_run_default_exits_zero_and_skips_execution(monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cast")

    def fail_run(*args, **kwargs):
        raise AssertionError("subprocess.run should not be called during dry run")

    monkeypatch.setattr("subprocess.run", fail_run)

    with pytest.raises(SystemExit) as excinfo:
        _run_script(ANVIL_DEMO, monkeypatch, [])

    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "Dry run only" in out
    assert "Planned steps" in out


def test_mcp_demo_dry_run_default_exits_zero_and_skips_execution(monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cast" if name == "cast" else None)

    def fail_run(*args, **kwargs):
        raise AssertionError("subprocess.run should not be called during dry run")

    class ForbiddenPopen:
        def __init__(self, *args, **kwargs):
            raise AssertionError("subprocess.Popen should not be called during dry run")

    monkeypatch.setattr("subprocess.run", fail_run)
    monkeypatch.setattr("subprocess.Popen", ForbiddenPopen)

    with pytest.raises(SystemExit) as excinfo:
        _run_script(MCP_DEMO, monkeypatch, [])

    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "Dry run only" in out
    assert "Planned MCP stdio steps" in out


@pytest.mark.parametrize("script_path", [ANVIL_DEMO, MCP_DEMO])
def test_non_local_rpc_refused_without_mainnet_override(script_path, monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cast")
    monkeypatch.delenv("SIC_MAINNET", raising=False)

    with pytest.raises(SystemExit) as excinfo:
        _run_script(script_path, monkeypatch, ["--rpc-url", "https://mainnet.base.org"])

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert "Refusing non-local RPC URL" in (captured.err or captured.out)


@pytest.mark.parametrize("script_path", [ANVIL_DEMO, MCP_DEMO])
def test_non_local_rpc_allowed_with_mainnet_override(script_path, monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cast")

    with pytest.raises(SystemExit) as excinfo:
        _run_script(script_path, monkeypatch, ["--rpc-url", "https://mainnet.base.org"], env={"SIC_MAINNET": "true"})

    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "Dry run only" in out
    assert "https://mainnet.base.org" in out


def test_anvil_print_plan_redacts_private_keys(monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/cast")
    poster_key = "0x" + "1" * 64
    worker_key = "0x" + "2" * 64

    with pytest.raises(SystemExit) as excinfo:
        _run_script(
            ANVIL_DEMO,
            monkeypatch,
            ["--poster-key", poster_key, "--worker-key", worker_key],
        )

    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert poster_key not in out
    assert worker_key not in out
    assert "[REDACTED]" in out or "…" in out


def test_mcp_redact_masks_full_private_keys():
    module = _load_module(MCP_DEMO, "test_mcp_redact")
    secret = "0x" + "a" * 64
    rendered = module.redact(f"poster={secret}")
    assert secret not in rendered
    assert "[REDACTED]" in rendered or "…" in rendered


def test_mcp_write_gate_env_is_only_built_for_execute_path(monkeypatch):
    module = _load_module(MCP_DEMO, "test_mcp_execute")
    captured_envs = []
    launched = []

    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/npx" if name == "npx" else "/usr/bin/cast")
    monkeypatch.setattr(module.os, "environ", {"BASE_ENV": "present"})

    class FakeMcpClient:
        def __init__(self, cmd, env):
            launched.append(cmd)
            captured_envs.append(env)

        def initialize(self):
            return {"serverInfo": {"name": "fake"}}

        def tools_list(self):
            return [{"name": name} for name in ["sic_config", "sic_quote", "sic_post_task", "sic_claim", "sic_submit", "sic_accept"]]

        def call_tool(self, name, arguments):
            payload = {"tx": f"0x{name}", "taskId": "1", "feeBps": "0"}
            return {"content": [{"type": "text", "text": json.dumps(payload)}]}

        def close(self):
            return None

    balances = [
        5_000_000,
        1_000_000,
        0,
        2_500_000,
        3_500_000,
        0,
    ]

    def fake_wallet_address(private_key, cast_bin):
        return "0x" + ("1" * 40 if private_key == module.DEFAULT_POSTER_KEY else "2" * 40)

    def fake_read_balance(addr, rpc_url, usdc, cast_bin):
        return balances.pop(0)

    monkeypatch.setattr(module, "wallet_address", fake_wallet_address)
    monkeypatch.setattr(module, "read_balance", fake_read_balance)
    monkeypatch.setattr(module, "McpClient", FakeMcpClient)

    monkeypatch.setattr(module.sys, "argv", [str(MCP_DEMO), "--amount-usdc", "2.5"])
    assert module.main() == 0
    assert launched == []
    assert captured_envs == []

    monkeypatch.setattr(module.sys, "argv", [str(MCP_DEMO), "--execute", "--amount-usdc", "2.5"])
    assert module.main() == 0
    assert len(captured_envs) == 2
    for env in captured_envs:
        assert env["SIC_MCP_ALLOW_WRITES"] == "true"
        assert env["SIC_MCP_MAX_TASK_USDC"] == "2.5"
        assert env["SIC_RPC_URL"] == "http://127.0.0.1:8545"
        assert env["BASE_ENV"] == "present"
        assert env["SIC_PRIVATE_KEY"] in {
            module.DEFAULT_POSTER_KEY,
            module.DEFAULT_WORKER_KEY,
        }
