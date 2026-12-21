from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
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
DEFAULT_CAST_BIN = "cast"
TREASURY_ADDRESS = "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
USDC_DECIMALS = 6
DEMO_SPEC = "local anvil two-agent round-trip demo spec"
DEMO_RESULT = "local anvil two-agent round-trip demo result"


@dataclass
class Config:
    rpc_url: str
    usdc_address: str
    escrow_address: str
    poster_key: str
    worker_key: str
    amount_units: int
    cast_bin: str
    execute: bool


class DemoError(RuntimeError):
    pass


def redact(value: str) -> str:
    if sic_redact is not None:
        return sic_redact(value)
    return value[:6] + "…" if len(value) > 6 else "[REDACTED]"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a local Anvil escrow round trip via cast.")
    parser.add_argument("--execute", action="store_true", help="actually send transactions")
    parser.add_argument("--rpc-url", default=os.environ.get("RPC_URL", DEFAULT_RPC_URL), help="RPC URL")
    parser.add_argument("--usdc-address", default=os.environ.get("USDC_ADDRESS", DEFAULT_USDC_ADDRESS), help="MockUSDC address")
    parser.add_argument("--escrow-address", default=os.environ.get("ESCROW_ADDRESS", DEFAULT_ESCROW_ADDRESS), help="SICEscrow address")
    parser.add_argument("--poster-key", default=os.environ.get("POSTER_KEY", DEFAULT_POSTER_KEY), help="poster private key")
    parser.add_argument("--worker-key", default=os.environ.get("WORKER_KEY", DEFAULT_WORKER_KEY), help="worker private key")
    parser.add_argument("--amount-usdc", default=os.environ.get("AMOUNT_USDC", DEFAULT_AMOUNT_USDC), help="amount in USDC, default 1.0")
    parser.add_argument("--cast-bin", default=os.environ.get("CAST_BIN", DEFAULT_CAST_BIN), help="cast binary path or name")
    return parser.parse_args()


def ensure_local_rpc(rpc_url: str) -> None:
    parsed = urlparse(rpc_url)
    host = (parsed.hostname or "").lower()
    allowed_hosts = {"127.0.0.1", "localhost", "::1"}
    if host not in allowed_hosts and os.environ.get("SIC_MAINNET", "").lower() != "true":
        raise DemoError("Refusing non-local RPC URL unless SIC_MAINNET=true is set.")


def amount_to_units(amount_usdc: str) -> int:
    try:
        quantized = Decimal(amount_usdc).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    except Exception as exc:
        raise DemoError(f"Invalid AMOUNT_USDC value: {amount_usdc}") from exc
    if quantized <= 0:
        raise DemoError("AMOUNT_USDC must be positive.")
    return int((quantized * Decimal(10**USDC_DECIMALS)).to_integral_exact())


def build_config(args: argparse.Namespace) -> Config:
    ensure_local_rpc(args.rpc_url)
    cast_bin = args.cast_bin
    if os.path.sep not in cast_bin and shutil.which(cast_bin) is None:
        raise DemoError(f"cast binary not found: {cast_bin}")
    if os.path.sep in cast_bin and not Path(cast_bin).exists():
        raise DemoError(f"cast binary not found: {cast_bin}")
    return Config(
        rpc_url=args.rpc_url,
        usdc_address=args.usdc_address,
        escrow_address=args.escrow_address,
        poster_key=args.poster_key,
        worker_key=args.worker_key,
        amount_units=amount_to_units(args.amount_usdc),
        cast_bin=cast_bin,
        execute=args.execute,
    )


def run_cmd(cmd: list[str], expect_json: bool = False) -> str:
    try:
        proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise DemoError(f"cast binary not found: {cmd[0]}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").strip()
        stdout = (exc.stdout or "").strip()
        detail = stderr or stdout or str(exc)
        raise DemoError(f"cast command failed: {' '.join(cmd)}\n{detail}") from exc
    output = (proc.stdout or "").strip()
    if expect_json:
        try:
            json.loads(output)
        except json.JSONDecodeError as exc:
            raise DemoError(f"Expected JSON from cast but got: {output}") from exc
    return output


def run_cast(config: Config, cast_args: list[str], private_key: str | None = None, expect_json: bool = False, include_rpc: bool = True) -> str:
    cmd = [config.cast_bin, *cast_args]
    if private_key is not None:
        cmd.extend(["--private-key", private_key])
    if include_rpc:
        cmd.extend(["--rpc-url", config.rpc_url])
    return run_cmd(cmd, expect_json=expect_json)


def wallet_address(config: Config, private_key: str) -> str:
    return run_cast(config, ["wallet", "address"], private_key=private_key, include_rpc=False)


def rpc_ping(config: Config) -> None:
    try:
        run_cast(config, ["block-number"])
    except DemoError as exc:
        raise DemoError(f"RPC unreachable at {config.rpc_url}: {exc}") from exc


def read_uint_call(config: Config, target: str, signature: str, *args: str) -> int:
    out = run_cast(config, ["call", target, signature, *args])
    token = out.split()[0]
    return int(token, 0)


def send_tx(config: Config, target: str, signature: str, args: list[str], private_key: str) -> tuple[str, int]:
    out = run_cast(config, ["send", target, signature, *args, "--json"], private_key=private_key, expect_json=True)
    data = json.loads(out)
    tx_hash = data.get("transactionHash")
    status_hex = data.get("status", "0x0")
    if not tx_hash:
        raise DemoError(f"Missing transactionHash in cast output: {out}")
    status = int(status_hex, 16)
    return tx_hash, status


def now_timestamp(config: Config) -> int:
    return int(run_cast(config, ["block", "latest", "--field", "timestamp"]))


def fmt_units(value: int) -> str:
    return f"{Decimal(value) / Decimal(10**USDC_DECIMALS):.6f}"


def print_plan(config: Config) -> None:
    print("Dry run only. Planned steps:")
    print(f"- poster={redact(config.poster_key)} worker={redact(config.worker_key)}")
    print(f"- rpc_url={config.rpc_url}")
    print(f"- usdc={config.usdc_address} escrow={config.escrow_address}")
    print(f"- amount_units={config.amount_units} ({fmt_units(config.amount_units)} USDC)")
    print("- read initial balances")
    print("- approve escrow")
    print("- postTask(deadline=now+3600, specHash=keccak(demo spec))")
    print("- claimTask")
    print("- submitResult(resultHash=sha256(demo result))")
    print("- acceptTask")
    print("- read final balances and assert deltas")


def print_tx(step: str, tx_hash: str, status: int) -> None:
    print(f"{step}: tx={tx_hash} status={status}")


def balances(config: Config, poster: str, worker: str) -> dict[str, int]:
    return {
        "poster": read_uint_call(config, config.usdc_address, "balanceOf(address)(uint256)", poster),
        "worker": read_uint_call(config, config.usdc_address, "balanceOf(address)(uint256)", worker),
        "treasury": read_uint_call(config, config.usdc_address, "balanceOf(address)(uint256)", TREASURY_ADDRESS),
        "escrow": read_uint_call(config, config.usdc_address, "balanceOf(address)(uint256)", config.escrow_address),
    }


def print_summary(task_id: int, fee_bps: int, initial: dict[str, int], final: dict[str, int]) -> None:
    print("SUMMARY TABLE (raw units)")
    print(f"taskId={task_id}")
    print(f"feeBps={fee_bps}")
    print("account    initial      final        delta")
    for name in ["poster", "worker", "treasury", "escrow"]:
        delta = final[name] - initial[name]
        print(f"{name:<9}{initial[name]:>12}{final[name]:>12}{delta:>12}")


def assert_deltas(amount: int, fee_bps: int, initial: dict[str, int], final: dict[str, int]) -> None:
    fee = amount * fee_bps // 10_000
    worker_amount = amount - fee
    expected = {
        "poster": -amount,
        "worker": worker_amount,
        "treasury": fee,
        "escrow": 0,
    }
    for name, want in expected.items():
        got = final[name] - initial[name]
        if got != want:
            raise DemoError(f"Assertion failed for {name}: expected delta {want}, got {got}")
    if final["escrow"] != 0:
        raise DemoError(f"Assertion failed for escrow final balance: expected 0, got {final['escrow']}")


def determine_task_id(config: Config, before_id: int, tx_hash: str) -> int:
    try:
        receipt = run_cast(config, ["receipt", tx_hash, "--json"], expect_json=True)
        data = json.loads(receipt)
        for log in data.get("logs", []):
            topics = log.get("topics") or []
            if len(topics) >= 2 and str(log.get("address", "")).lower() == config.escrow_address.lower():
                candidate = int(topics[1], 16)
                if candidate > 0:
                    return candidate
    except DemoError:
        pass
    after_id = read_uint_call(config, config.escrow_address, "nextTaskId()(uint256)")
    if after_id > before_id:
        return after_id - 1
    raise DemoError("Failed to determine taskId from receipt and nextTaskId did not advance.")


def execute_demo(config: Config) -> None:
    rpc_ping(config)
    poster = wallet_address(config, config.poster_key)
    worker = wallet_address(config, config.worker_key)
    fee_bps = read_uint_call(config, config.escrow_address, "feeBps()(uint16)")
    initial = balances(config, poster, worker)
    print("Initial balances:", initial)

    tx_hash, status = send_tx(
        config,
        config.usdc_address,
        "approve(address,uint256)",
        [config.escrow_address, str(config.amount_units)],
        config.poster_key,
    )
    print_tx("approve", tx_hash, status)
    if status != 1:
        raise DemoError("approve transaction failed")

    before_id = read_uint_call(config, config.escrow_address, "nextTaskId()(uint256)")
    deadline = now_timestamp(config) + 3600
    spec_hash = run_cast(config, ["keccak", DEMO_SPEC], include_rpc=False)
    tx_hash, status = send_tx(
        config,
        config.escrow_address,
        "postTask(uint256,uint64,bytes32)",
        [str(config.amount_units), str(deadline), spec_hash],
        config.poster_key,
    )
    print_tx("postTask", tx_hash, status)
    if status != 1:
        raise DemoError("postTask transaction failed")
    task_id = determine_task_id(config, before_id, tx_hash)

    tx_hash, status = send_tx(
        config,
        config.escrow_address,
        "claimTask(uint256)",
        [str(task_id)],
        config.worker_key,
    )
    print_tx("claimTask", tx_hash, status)
    if status != 1:
        raise DemoError("claimTask transaction failed")

    result_hash = "0x" + hashlib.sha256(DEMO_RESULT.encode("utf-8")).hexdigest()
    tx_hash, status = send_tx(
        config,
        config.escrow_address,
        "submitResult(uint256,bytes32)",
        [str(task_id), result_hash],
        config.worker_key,
    )
    print_tx("submitResult", tx_hash, status)
    if status != 1:
        raise DemoError("submitResult transaction failed")

    tx_hash, status = send_tx(
        config,
        config.escrow_address,
        "acceptTask(uint256)",
        [str(task_id)],
        config.poster_key,
    )
    print_tx("acceptTask", tx_hash, status)
    if status != 1:
        raise DemoError("acceptTask transaction failed")

    final = balances(config, poster, worker)
    print("Final balances:", final)
    assert_deltas(config.amount_units, fee_bps, initial, final)
    print_summary(task_id, fee_bps, initial, final)


if __name__ == "__main__":
    try:
        args = parse_args()
        config = build_config(args)
        if not config.execute:
            print_plan(config)
            raise SystemExit(0)
        execute_demo(config)
    except DemoError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
