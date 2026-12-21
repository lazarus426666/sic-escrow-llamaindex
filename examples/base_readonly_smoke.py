#!/usr/bin/env python3
"""Read-only Base mainnet smoke check for the SIC escrow contract.

This script NEVER signs and NEVER sends a transaction. It only issues four
JSON-RPC methods: eth_chainId, eth_blockNumber, eth_getCode and eth_call.

Safety gate: the default RPC is a non-local (public) endpoint, so the script
refuses to run unless SIC_MAINNET=true is set -- same convention as the rest of
the demos in this repository.

Usage:
    SIC_MAINNET=true python examples/base_readonly_smoke.py
    SIC_MAINNET=true python examples/base_readonly_smoke.py --json
    SIC_MAINNET=true python examples/base_readonly_smoke.py --rpc-url http://127.0.0.1:8545

Exit codes: 0 = all checks pass, 2 = RPC gate refused, 3 = a check failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

DEFAULT_RPC_URL = "https://mainnet.base.org"
USER_AGENT = "sic-llamaindex-readonly-smoke/1.0"

# Deployed SIC escrow + Base USDC (mainnet).
ESCROW_ADDRESS = "0x6a156bb17046cb941b79ac7691b242163f98a472"
BASE_USDC_ADDRESS = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

EXPECTED_CHAIN_ID = 8453
EXPECTED_FEE_BPS = 50
USDC_DECIMALS = 6

# Function selectors (precomputed keccak256 4-byte prefixes, so no extra dep).
SEL_NEXT_TASK_ID = "0xfdc3d8d7"  # nextTaskId()
SEL_OWNER = "0x8da5cb5b"  # owner()
SEL_FEE_BPS = "0x24a9d853"  # feeBps()
SEL_USDC = "0x3e413bee"  # usdc()
SEL_GET_TASK = "0x1d65e77e"  # getTask(uint256)
SEL_BALANCE_OF = "0x70a08231"  # balanceOf(address)

# getTask(uint256) returns 11 static words (352 bytes):
# (address poster, address worker, uint256 amount, uint64 deadline,
#  uint64 postedAt, uint64 submittedAt, uint16 feeBpsSnapshot, uint8 status,
#  bytes32 specHash, bytes32 resultHash, bytes32 disputeReasonHash)
TASK_WORDS = 11

STATUS_NAMES = [
    "None",
    "Open",
    "Assigned",
    "Submitted",
    "Disputed",
    "Accepted",
    "Refunded",
    "Resolved",
    "Cancelled",
]


class RpcError(RuntimeError):
    """Raised when the JSON-RPC endpoint answers with an error envelope."""


class CheckFailed(RuntimeError):
    """Raised when a contract value does not match the expected value."""


def ensure_mainnet_opt_in(rpc_url: str) -> None:
    """Allow a non-local endpoint only when SIC_MAINNET=true is set."""
    host = (urlparse(rpc_url).hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return
    if os.environ.get("SIC_MAINNET", "").lower() != "true":
        print(
            "Refusing non-local RPC URL unless SIC_MAINNET=true is set "
            f"(got {rpc_url!r}).",
            file=sys.stderr,
        )
        raise SystemExit(2)


def rpc_call(rpc_url: str, method: str, params: list) -> object:
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode()
    request = urllib.request.Request(
        rpc_url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.loads(response.read().decode())
    if "error" in body and body["error"] is not None:
        raise RpcError(str(body["error"].get("message", body["error"])))
    return body["result"]


def eth_call(rpc_url: str, to: str, data: str) -> str:
    return str(rpc_call(rpc_url, "eth_call", [{"to": to, "data": data}, "latest"]))


def word(hex_data: str, index: int) -> int:
    start = 2 + index * 64
    return int(hex_data[start : start + 64], 16)


def word_address(hex_data: str, index: int) -> str:
    return "0x" + hex_data[2 + index * 64 + 24 : 2 + (index + 1) * 64]


def word_bytes32(hex_data: str, index: int) -> str:
    return "0x" + hex_data[2 + index * 64 : 2 + (index + 1) * 64]


def usdc_amount(raw: int) -> str:
    return f"{raw / (10**USDC_DECIMALS):.6f}"


def decode_task(hex_data: str) -> dict:
    if (len(hex_data) - 2) < TASK_WORDS * 64:
        raise CheckFailed(f"getTask returned {len(hex_data)} hex chars, expected 706")
    status = word(hex_data, 7)
    return {
        "poster": word_address(hex_data, 0),
        "worker": word_address(hex_data, 1),
        "amount_units": word(hex_data, 2),
        "amount_usdc": usdc_amount(word(hex_data, 2)),
        "deadline": word(hex_data, 3),
        "posted_at": word(hex_data, 4),
        "submitted_at": word(hex_data, 5),
        "fee_bps_snapshot": word(hex_data, 6),
        "status_code": status,
        "status": STATUS_NAMES[status] if status < len(STATUS_NAMES) else "Unknown",
        "spec_hash": word_bytes32(hex_data, 8),
        "result_hash": word_bytes32(hex_data, 9),
        "dispute_reason_hash": word_bytes32(hex_data, 10),
    }


def collect(rpc_url: str) -> dict:
    chain_id = int(str(rpc_call(rpc_url, "eth_chainId", [])), 16)
    block_number = int(str(rpc_call(rpc_url, "eth_blockNumber", [])), 16)
    code = str(rpc_call(rpc_url, "eth_getCode", [ESCROW_ADDRESS, "latest"]))
    code_size = (len(code) - 2) // 2 if code.startswith("0x") else 0

    report: dict = {
        "rpc_url": rpc_url,
        "chain_id": chain_id,
        "block_number": block_number,
        "escrow": ESCROW_ADDRESS,
        "escrow_code_bytes": code_size,
        "checks": {},
        "tasks": [],
        "task_not_found": [],
    }
    report["checks"]["chain_is_base"] = chain_id == EXPECTED_CHAIN_ID
    report["checks"]["escrow_has_code"] = code_size > 0

    if code_size == 0:
        return report

    report["next_task_id"] = int(eth_call(rpc_url, ESCROW_ADDRESS, SEL_NEXT_TASK_ID), 16)
    report["owner"] = word_address(eth_call(rpc_url, ESCROW_ADDRESS, SEL_OWNER), 0)
    report["fee_bps"] = int(eth_call(rpc_url, ESCROW_ADDRESS, SEL_FEE_BPS), 16)
    report["usdc"] = word_address(eth_call(rpc_url, ESCROW_ADDRESS, SEL_USDC), 0)
    report["usdc_matches_base"] = report["usdc"].lower() == BASE_USDC_ADDRESS.lower()

    balance_data = SEL_BALANCE_OF + "0" * 24 + ESCROW_ADDRESS[2:].lower()
    report["escrow_usdc_units"] = int(eth_call(rpc_url, BASE_USDC_ADDRESS, balance_data), 16)
    report["escrow_usdc"] = usdc_amount(report["escrow_usdc_units"])

    report["checks"]["fee_bps_is_50"] = report["fee_bps"] == EXPECTED_FEE_BPS
    report["checks"]["usdc_matches_base"] = report["usdc_matches_base"]
    report["checks"]["has_tasks"] = report["next_task_id"] > 0

    for task_id in range(report["next_task_id"]):
        calldata = SEL_GET_TASK + f"{task_id:064x}"
        try:
            raw = eth_call(rpc_url, ESCROW_ADDRESS, calldata)
        except RpcError as exc:
            report["task_not_found"].append({"task_id": task_id, "reason": str(exc)[:80]})
            continue
        if len(raw) < 2 + TASK_WORDS * 64:
            report["task_not_found"].append({"task_id": task_id, "reason": "short return"})
            continue
        report["tasks"].append({"task_id": task_id, **decode_task(raw)})
    return report


def render(report: dict) -> str:
    lines = [
        "SIC escrow -- read-only Base mainnet smoke",
        f"rpc            : {report['rpc_url']}",
        f"chain_id       : {report['chain_id']} (expected {EXPECTED_CHAIN_ID})",
        f"block          : {report['block_number']}",
        f"escrow         : {report['escrow']}",
        f"code size      : {report['escrow_code_bytes']} bytes",
    ]
    if "next_task_id" in report:
        lines.append(f"nextTaskId     : {report['next_task_id']}")
        lines.append(f"owner          : {report['owner']}")
        lines.append(f"feeBps         : {report['fee_bps']}")
        lines.append(f"usdc()         : {report['usdc']}")
        lines.append(f"escrow USDC    : {report['escrow_usdc']}")
        lines.append(f"tasks decoded  : {len(report['tasks'])} of {report['next_task_id']}")
        if report["task_not_found"]:
            ids = ", ".join(str(t["task_id"]) for t in report["task_not_found"])
            lines.append(f"not found      : {ids}")
        for task in report["tasks"]:
            lines.append(
                f"  task {task['task_id']:>2}: status={task['status']} "
                f"amount={task['amount_usdc']} USDC "
                f"poster={task['poster']} worker={task['worker']}"
            )
    lines.append("checks:")
    for name, ok in report["checks"].items():
        lines.append(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rpc-url", default=os.environ.get("SIC_RPC_URL", DEFAULT_RPC_URL))
    parser.add_argument("--json", action="store_true", help="emit one JSON object")
    args = parser.parse_args(argv)

    ensure_mainnet_opt_in(args.rpc_url)

    failed: list[str] = []
    try:
        report = collect(args.rpc_url)
    except (urllib.error.URLError, RpcError, CheckFailed, ValueError) as exc:
        print(f"Read-only smoke failed to complete: {exc}", file=sys.stderr)
        return 3

    for name, ok in report["checks"].items():
        if not ok:
            failed.append(name)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render(report))

    if failed:
        print("FAILED CHECKS: " + ", ".join(failed), file=sys.stderr)
        return 3
    print("RESULT: OK (read-only, no transactions sent)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
