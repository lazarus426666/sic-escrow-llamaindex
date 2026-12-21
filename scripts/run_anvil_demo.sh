#!/usr/bin/env bash
set -euo pipefail

SIC_ESCROW_REPO_URL="https://github.com/siccfo/sic-escrow.git"
SIC_ESCROW_PIN="834b12def092c0008672f57defca35391e0a1e04" # main SHA from GitHub API on 2026-12-21
DEFAULT_RPC_URL="http://127.0.0.1:8545"
DEFAULT_ANVIL_PORT="8545"
DEFAULT_DEPLOYER_KEY="0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage: ./scripts/run_anvil_demo.sh [options]

One-command local Anvil demo runner for the sic-escrow LlamaIndex examples.

Options:
  --execute          Start/deploy/run the live demo flow and send transactions.
                     Without this flag, print the planned steps and exit 0.
  --with-mcp         Also run examples/mcp_two_agent_demo.py (requires npx).
  --with-tests       Run python -m pytest -q after the demos.
  --sic-repo PATH    Use an existing local sic-escrow checkout instead of cloning.
  --rpc-url URL      RPC URL to use. Default: http://127.0.0.1:8545
  --anvil-port PORT  Port for a managed Anvil instance. Default: 8545
  --python BIN       Python interpreter. Default: ./\.venv/bin/python if present, else python3
  --keep-anvil       Leave a managed Anvil process running on exit.
  --help             Show this help and exit 0.
EOF
}

EXECUTE=0
WITH_MCP=0
WITH_TESTS=0
KEEP_ANVIL=0
SIC_REPO=""
RPC_URL="$DEFAULT_RPC_URL"
ANVIL_PORT="$DEFAULT_ANVIL_PORT"
if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
else
  PYTHON_BIN="python3"
fi
ANVIL_BIN="${ANVIL_BIN:-anvil}"
FORGE_BIN="${FORGE_BIN:-forge}"
CAST_BIN="${CAST_BIN:-cast}"
MANAGED_ANVIL_PID=""
TMP_ROOT=""
CLONE_DIR=""
DEPLOY_REPO=""
STARTED_ANVIL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --execute) EXECUTE=1 ;;
    --with-mcp) WITH_MCP=1 ;;
    --with-tests) WITH_TESTS=1 ;;
    --sic-repo)
      [[ $# -ge 2 ]] || { echo "ERROR: --sic-repo requires a path" >&2; exit 2; }
      SIC_REPO="$2"
      shift
      ;;
    --rpc-url)
      [[ $# -ge 2 ]] || { echo "ERROR: --rpc-url requires a value" >&2; exit 2; }
      RPC_URL="$2"
      shift
      ;;
    --anvil-port)
      [[ $# -ge 2 ]] || { echo "ERROR: --anvil-port requires a value" >&2; exit 2; }
      ANVIL_PORT="$2"
      shift
      ;;
    --python)
      [[ $# -ge 2 ]] || { echo "ERROR: --python requires a value" >&2; exit 2; }
      PYTHON_BIN="$2"
      shift
      ;;
    --keep-anvil) KEEP_ANVIL=1 ;;
    --help)
      usage
      exit 0
      ;;
    *)
      echo "ERROR: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

cleanup() {
  if [[ -n "$MANAGED_ANVIL_PID" && "$KEEP_ANVIL" -eq 0 ]]; then
    kill "$MANAGED_ANVIL_PID" >/dev/null 2>&1 || true
    wait "$MANAGED_ANVIL_PID" >/dev/null 2>&1 || true
  fi
  if [[ -n "$TMP_ROOT" && -d "$TMP_ROOT" ]]; then
    rm -rf "$TMP_ROOT"
  fi
}
trap cleanup EXIT

require_tool() {
  local tool_name="$1"
  local tool_cmd="$2"
  local hint="$3"
  if [[ "$tool_cmd" == */* ]]; then
    [[ -x "$tool_cmd" ]] && return 0
  elif command -v "$tool_cmd" >/dev/null 2>&1; then
    return 0
  fi
  echo "MISSING: $tool_name" >&2
  if [[ -n "$hint" ]]; then
    echo "$hint" >&2
  fi
  exit 2
}

print_dry_run_plan() {
  echo "Dry run only. Planned steps:"
  echo "- verify required tools for the requested mode"
  if [[ "$WITH_TESTS" -eq 1 ]]; then
    echo "- run $PYTHON_BIN -m pytest -q"
  fi
  if [[ "$WITH_MCP" -eq 1 ]]; then
    echo "- MCP demo requested; will require npx -y sic-escrow-mcp on --execute"
  fi
  echo "- no deploy, no Anvil startup, no transactions without --execute"
  echo "- planned live flow with --execute:"
  echo "  1) prepare sic-escrow upstream checkout at pinned commit $SIC_ESCROW_PIN"
  echo "  2) start Anvil on port $ANVIL_PORT if RPC is not already serving chain id 31337"
  echo "  3) deploy MockUSDC and SICEscrow from upstream checkout via forge"
  echo "  4) parse broadcast/DeployLocal.s.sol/31337/run-latest.json with python3 to discover addresses"
  echo "  5) export USDC_ADDRESS, ESCROW_ADDRESS, SIC_RPC_URL, SIC_MAINNET=false"
  echo "  6) run $PYTHON_BIN examples/anvil_two_agent_demo.py --execute --rpc-url $RPC_URL"
  if [[ "$WITH_MCP" -eq 1 ]]; then
    echo "  7) run $PYTHON_BIN examples/mcp_two_agent_demo.py --execute --rpc-url $RPC_URL"
  fi
  if [[ "$WITH_TESTS" -eq 1 ]]; then
    echo "  8) run $PYTHON_BIN -m pytest -q"
  fi
}

require_tool "git" "git" "Install Git from your system package manager."
require_tool "python3" "python3" "Install Python 3 from your system package manager."
require_tool "anvil" "$ANVIL_BIN" "Install Foundry: https://book.getfoundry.sh/getting-started/installation"
require_tool "forge" "$FORGE_BIN" "Install Foundry: https://book.getfoundry.sh/getting-started/installation"
require_tool "cast" "$CAST_BIN" "Install Foundry: https://book.getfoundry.sh/getting-started/installation"
if [[ "$WITH_MCP" -eq 1 ]]; then
  require_tool "npx" "npx" "Install Node.js and npm so npx is available."
fi
require_tool "python" "$PYTHON_BIN" "Pass --python BIN or create a local virtual environment."

if [[ "$EXECUTE" -eq 0 ]]; then
  print_dry_run_plan
  exit 0
fi

if [[ -n "$SIC_REPO" ]]; then
  DEPLOY_REPO="$SIC_REPO"
  if [[ ! -d "$DEPLOY_REPO/.git" ]]; then
    echo "ERROR: --sic-repo must point to an existing git checkout" >&2
    exit 2
  fi
else
  TMP_ROOT="$(mktemp -d)"
  CLONE_DIR="$TMP_ROOT/sic-escrow"
  echo "Cloning upstream repo at pinned commit $SIC_ESCROW_PIN"
  if ! git clone --depth 1 "$SIC_ESCROW_REPO_URL" "$CLONE_DIR"; then
    echo "WARNING: failed to clone $SIC_ESCROW_REPO_URL" >&2
    echo "WARNING: rerun with --sic-repo PATH to a local sic-escrow checkout" >&2
    exit 1
  fi
  git -C "$CLONE_DIR" fetch --depth 1 origin "$SIC_ESCROW_PIN" >/dev/null 2>&1 || true
  git -C "$CLONE_DIR" checkout --detach "$SIC_ESCROW_PIN" >/dev/null 2>&1 || {
    echo "WARNING: failed to checkout pinned commit $SIC_ESCROW_PIN in cloned repo" >&2
    exit 1
  }
  DEPLOY_REPO="$CLONE_DIR"
fi

if [[ ! -f "$DEPLOY_REPO/script/DeployLocal.s.sol" ]]; then
  echo "ERROR: missing upstream deploy script in checkout: script/DeployLocal.s.sol" >&2
  exit 1
fi

if "$CAST_BIN" chain-id --rpc-url "$RPC_URL" >/dev/null 2>&1; then
  existing_chain_id="$($CAST_BIN chain-id --rpc-url "$RPC_URL")"
  if [[ "$existing_chain_id" != "31337" ]]; then
    echo "ERROR: RPC already available at $RPC_URL but chain id is $existing_chain_id, expected 31337" >&2
    exit 1
  fi
  echo "Using existing RPC at $RPC_URL (chain id 31337)"
else
  echo "Starting Anvil on port $ANVIL_PORT"
  "$ANVIL_BIN" --chain-id 31337 --port "$ANVIL_PORT" >/dev/null 2>&1 &
  MANAGED_ANVIL_PID=$!
  STARTED_ANVIL=1
  for _ in $(seq 1 30); do
    if "$CAST_BIN" chain-id --rpc-url "$RPC_URL" >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  if ! "$CAST_BIN" chain-id --rpc-url "$RPC_URL" >/dev/null 2>&1; then
    echo "ERROR: Anvil did not become ready at $RPC_URL" >&2
    exit 1
  fi
fi

export PRIVATE_KEY="$DEFAULT_DEPLOYER_KEY"
export MAX_TASK_AMOUNT="100000000"
export MAX_TOTAL_ESCROWED="1000000000"

echo "Deploying contracts from upstream checkout"
(
  cd "$DEPLOY_REPO"
  "$FORGE_BIN" script script/DeployLocal.s.sol --rpc-url "$RPC_URL" --broadcast
)

ARTIFACT_PATH="$DEPLOY_REPO/broadcast/DeployLocal.s.sol/31337/run-latest.json"
if [[ ! -f "$ARTIFACT_PATH" ]]; then
  echo "ERROR: missing Foundry broadcast artifact: $ARTIFACT_PATH" >&2
  exit 1
fi

mapfile -t deployed_addresses < <(python3 - "$ARTIFACT_PATH" <<'PY'
import json
import sys
from pathlib import Path
path = Path(sys.argv[1])
data = json.loads(path.read_text())
created = []
for tx in data.get("transactions", []):
    if tx.get("transactionType") == "CREATE":
        name = tx.get("contractName") or ""
        addr = tx.get("contractAddress") or ""
        if name in {"MockUSDC", "SICEscrow"} and addr:
            created.append((name, addr))
seen = {}
for name, addr in created:
    seen[name] = addr
for key in ("MockUSDC", "SICEscrow"):
    if key not in seen:
        raise SystemExit(f"missing {key} in broadcast artifact")
print(seen["MockUSDC"])
print(seen["SICEscrow"])
PY
)
USDC_ADDRESS="${deployed_addresses[0]}"
ESCROW_ADDRESS="${deployed_addresses[1]}"

echo "USDC_ADDRESS=$USDC_ADDRESS"
echo "ESCROW_ADDRESS=$ESCROW_ADDRESS"

export USDC_ADDRESS
export ESCROW_ADDRESS
export SIC_RPC_URL="$RPC_URL"
export SIC_MAINNET="false"
export RPC_URL

echo "Running cast-based demo"
"$PYTHON_BIN" examples/anvil_two_agent_demo.py --execute --rpc-url "$RPC_URL"

if [[ "$WITH_MCP" -eq 1 ]]; then
  echo "Running MCP stdio demo"
  "$PYTHON_BIN" examples/mcp_two_agent_demo.py --execute --rpc-url "$RPC_URL"
fi

if [[ "$WITH_TESTS" -eq 1 ]]; then
  echo "Running test suite"
  "$PYTHON_BIN" -m pytest -q
fi
