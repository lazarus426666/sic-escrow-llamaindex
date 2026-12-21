from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from urllib.parse import urlparse

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    from sic_llamaindex import redact as sic_redact
except Exception:
    sic_redact = None

DEFAULT_RPC_URL = "http://127.0.0.1:8545"
DEFAULT_USDC_ADDRESS = "0x5FbDB2315678afecb367f032d93F642f64180aa3"
DEFAULT_ESCROW_ADDRESS = "0xe7f1725E7734CE288F8367e1Bb143E90bb3F0512"
DEFAULT_POSTER_KEY = "0x7c852118294e51e653712a81e05800f419141751be58f605c371e15141b007a6"
DEFAULT_WORKER_KEY = "0x47e179ec197488593b187f80a00eb0da91f1b9d0b13f8733639f19c30a34926a"
DEFAULT_AMOUNT_USDC = "1.0"
DEFAULT_MCP_CMD = "npx -y sic-escrow-mcp"
TREASURY_ADDRESS = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
USDC_DECIMALS = 6
DEMO_SPEC = "local anvil mcp stdio demo spec"
DEMO_RESULT = "local anvil mcp stdio demo result"
JSONRPC = "2.0"
CAST_FALLBACK = "cast"


class DemoError(RuntimeError):
    pass


def redact(value: str) -> str:
    if sic_redact is not None:
        return sic_redact(value)
    import re
    value = re.sub(r'0x[0-9a-fA-F]{64}', lambda m: m.group(0)[:6] + "…" + m.group(0)[-4:], value)
    value = re.sub(r'(?<!0x)([0-9a-fA-F]{64})(?![0-9a-fA-F])', lambda m: m.group(0)[:4] + "…" + m.group(0)[-4:], value)
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a local Anvil escrow round trip via MCP stdio.")
    parser.add_argument("--execute", action="store_true", help="actually send transactions")
    parser.add_argument("--rpc-url", default=os.environ.get("RPC_URL", DEFAULT_RPC_URL), help="RPC URL")
    parser.add_argument("--usdc-address", default=os.environ.get("USDC_ADDRESS", DEFAULT_USDC_ADDRESS), help="MockUSDC address")
    parser.add_argument("--escrow-address", default=os.environ.get("ESCROW_ADDRESS", DEFAULT_ESCROW_ADDRESS), help="SICEscrow address")
    parser.add_argument("--poster-key", default=os.environ.get("POSTER_KEY", DEFAULT_POSTER_KEY), help="poster private key")
    parser.add_argument("--worker-key", default=os.environ.get("WORKER_KEY", DEFAULT_WORKER_KEY), help="worker private key")
    parser.add_argument("--amount-usdc", default=os.environ.get("AMOUNT_USDC", DEFAULT_AMOUNT_USDC), help="amount in USDC")
    parser.add_argument("--mcp-cmd", default=os.environ.get("MCP_CMD", DEFAULT_MCP_CMD), help="MCP server command")
    parser.add_argument("--cast-bin", default=os.environ.get("CAST_BIN"), help="cast binary path or name")
    return parser.parse_args()


def ensure_local_rpc(rpc_url: str) -> None:
    parsed = urlparse(rpc_url)
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"} and os.environ.get("SIC_MAINNET", "").lower() != "true":
        raise DemoError("Refusing non-local RPC URL unless SIC_MAINNET=true is set.")


def amount_to_units(amount_usdc: str) -> int:
    try:
        quantized = Decimal(amount_usdc).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    except Exception as exc:
        raise DemoError(f"Invalid AMOUNT_USDC value: {amount_usdc}") from exc
    if quantized <= 0:
        raise DemoError("AMOUNT_USDC must be positive.")
    return int((quantized * Decimal(10**USDC_DECIMALS)).to_integral_exact())


def run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return (proc.stdout or "").strip()


def resolve_cast(args: argparse.Namespace | None = None) -> str:
    if args and args.cast_bin:
        return args.cast_bin
    env = os.environ.get("CAST_BIN")
    if env and (os.path.isfile(env) or shutil.which(env)):
        return env
    found = shutil.which("cast")
    if found:
        return found
    return CAST_FALLBACK


def wallet_address(private_key: str, cast_bin: str) -> str:
    return run([cast_bin, "wallet", "address", "--private-key", private_key])


def read_balance(addr: str, rpc_url: str, usdc: str, cast_bin: str) -> int:
    out = run([cast_bin, "call", usdc, "balanceOf(address)(uint256)", addr, "--rpc-url", rpc_url])
    return int(out.split()[0], 0)


def format_usdc(raw: int) -> str:
    return f"{Decimal(raw) / Decimal(10**USDC_DECIMALS):.6f}"


def parse_json_text(result: dict) -> dict:
    content = result.get("content") or []
    if not content or content[0].get("type") != "text":
        raise DemoError(f"Unexpected MCP result payload: {result}")
    return json.loads(content[0]["text"])


class McpClient:
    def __init__(self, cmd: str, env: dict[str, str]):
        self.proc = subprocess.Popen(
            cmd,
            shell=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        self._id = 0

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()
            self.proc.wait(timeout=5)

    def request(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        payload = {"jsonrpc": JSONRPC, "id": self._id, "method": method}
        if params is not None:
            payload["params"] = params
        line = json.dumps(payload)
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + 30
        while time.time() < deadline:
            raw = self.proc.stdout.readline()
            if raw == "":
                err = self.proc.stderr.read()
                raise DemoError(f"MCP server exited while waiting for {method}: {redact(err)}")
            msg = json.loads(raw)
            if msg.get("id") == self._id:
                if "error" in msg:
                    raise DemoError(f"MCP {method} error: {redact(json.dumps(msg['error']))}")
                return msg["result"]
        raise DemoError(f"Timed out waiting for MCP response to {method}")

    def initialize(self) -> dict:
        return self.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "anvil-mcp-demo", "version": "0.1.0"}})

    def tools_list(self) -> list[dict]:
        return self.request("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        return self.request("tools/call", {"name": name, "arguments": arguments})


def tool_step(client: McpClient, tool: str, arguments: dict) -> dict:
    result = client.call_tool(tool, arguments)
    if result.get("isError"):
        raise DemoError(f"tool {tool} failed: {redact(json.dumps(parse_json_text(result)))}")
    parsed = parse_json_text(result)
    tx = parsed.get("tx")
    print(f"{tool}: args={json.dumps(arguments)}" + (f" tx={tx}" if tx else ""))
    return parsed


def print_plan(args: argparse.Namespace) -> None:
    print("Dry run only. Planned MCP stdio steps:")
    print(f"- poster={redact(args.poster_key)} worker={redact(args.worker_key)}")
    print(f"- rpc_url={args.rpc_url}")
    print(f"- usdc={args.usdc_address} escrow={args.escrow_address}")
    print(f"- amount={args.amount_usdc} USDC")
    print(f"- mcp_cmd={args.mcp_cmd}")
    print("- initialize -> tools/list")
    print("- sic_config -> sic_quote")
    print("- poster sic_post_task")
    print("- worker sic_claim -> sic_submit")
    print("- poster sic_accept")
    print("- verify before/after balances and exact deltas")


def main() -> int:
    args = parse_args()
    args.cast_bin = resolve_cast(args)
    ensure_local_rpc(args.rpc_url)
    amount_units = amount_to_units(args.amount_usdc)
    if not args.execute:
        print_plan(args)
        return 0
    if shutil.which("npx") is None:
        raise DemoError("npx not found")
    poster = wallet_address(args.poster_key, args.cast_bin)
    worker = wallet_address(args.worker_key, args.cast_bin)
    before = {
        "poster": read_balance(poster, args.rpc_url, args.usdc_address, args.cast_bin),
        "worker": read_balance(worker, args.rpc_url, args.usdc_address, args.cast_bin),
        "treasury": read_balance(TREASURY_ADDRESS, args.rpc_url, args.usdc_address, args.cast_bin),
    }
    print(f"before_balances={before}")
    common = {
        "SIC_RPC_URL": args.rpc_url,
        "SIC_USDC_ADDRESS": args.usdc_address,
        "SIC_ESCROW_ADDRESS": args.escrow_address,
        "SIC_MCP_ALLOW_WRITES": "true",
        "SIC_MCP_MAX_TASK_USDC": args.amount_usdc,
    }
    tools_used = []
    poster_client = McpClient(args.mcp_cmd, os.environ | common | {"SIC_PRIVATE_KEY": args.poster_key})
    worker_client = McpClient(args.mcp_cmd, os.environ | common | {"SIC_PRIVATE_KEY": args.worker_key})
    try:
        init = poster_client.initialize()
        print(f"initialize: server={init.get('serverInfo')}")
        poster_tools = [t["name"] for t in poster_client.tools_list()]
        worker_client.initialize()
        worker_tools = [t["name"] for t in worker_client.tools_list()]
        print(f"tools/list: {poster_tools}")
        if poster_tools != worker_tools:
            raise DemoError("poster/worker tool lists differ")
        for required in ["sic_config", "sic_quote", "sic_post_task", "sic_claim", "sic_submit", "sic_accept"]:
            if required not in poster_tools:
                raise DemoError(f"Missing required tool: {required}")
        tools_used.extend(["sic_config", "sic_quote", "sic_post_task", "sic_claim", "sic_submit", "sic_accept"])
        config = tool_step(poster_client, "sic_config", {})
        quote = tool_step(poster_client, "sic_quote", {"amountUsdc": args.amount_usdc})
        post = tool_step(poster_client, "sic_post_task", {"amountUsdc": args.amount_usdc, "inSeconds": "3600", "spec": DEMO_SPEC})
        task_id = int(post["taskId"])
        claim = tool_step(worker_client, "sic_claim", {"taskId": str(task_id)})
        submit = tool_step(worker_client, "sic_submit", {"taskId": str(task_id), "result": DEMO_RESULT})
        accept = tool_step(poster_client, "sic_accept", {"taskId": str(task_id)})
        after = {
            "poster": read_balance(poster, args.rpc_url, args.usdc_address, args.cast_bin),
            "worker": read_balance(worker, args.rpc_url, args.usdc_address, args.cast_bin),
            "treasury": read_balance(TREASURY_ADDRESS, args.rpc_url, args.usdc_address, args.cast_bin),
        }
        print(f"after_balances={after}")
        deltas = {k: after[k] - before[k] for k in before}
        print(f"deltas_raw={deltas}")
        expected = {"poster": -amount_units, "worker": amount_units - (amount_units * int(config['feeBps']) // 10000), "treasury": amount_units * int(config['feeBps']) // 10000}
        if deltas != expected:
            raise DemoError(f"Delta assertion failed: expected {expected}, got {deltas}")
        print(f"delta_assertions=poster {format_usdc(deltas['poster'])} worker +{format_usdc(deltas['worker'])} treasury +{format_usdc(deltas['treasury'])}")
        print(f"taskId={task_id}")
        print(f"tx_hashes={{'sic_post_task':'{post['tx']}','sic_claim':'{claim['tx']}','sic_submit':'{submit['tx']}','sic_accept':'{accept['tx']}'}}")
        return 0
    finally:
        poster_client.close()
        worker_client.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except DemoError as exc:
        print(redact(str(exc)), file=sys.stderr)
        raise SystemExit(1)
