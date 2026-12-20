"""
guards.py — write-safety gate for sic-escrow-llamaindex.

Responsibilities
----------------
1. Classify each of the 15 known MCP tool names as read-only or mutating.
2. Enforce SIC_MCP_ALLOW_WRITES env var — mutating calls are blocked by default.
3. Enforce SIC_MCP_MAX_TASK_USDC cap — parse `amount` from tool args (base units,
   1 USDC = 1_000_000), convert to float USDC, reject if over cap.
4. Deny-by-default for unknown tool names.
5. Provide redact() so private keys never appear in logs or LLM context.

All public symbols are importable from sic_llamaindex.guards.
"""

from __future__ import annotations

import os
import re
from typing import Any

# ---------------------------------------------------------------------------
# Tool classification
# ---------------------------------------------------------------------------

#: Tools that only read chain state — safe to call without write permission.
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {
        "sic_config",
        "sic_quote",
        "sic_list_tasks",
        "sic_read_task",
        "sic_preview_resolve",
    }
)

#: Tools that write to the chain — require SIC_MCP_ALLOW_WRITES=true.
MUTATING_TOOLS: frozenset[str] = frozenset(
    {
        "sic_post_task",
        "sic_assign_worker",
        "sic_claim",
        "sic_submit",
        "sic_accept",
        "sic_finalize",
        "sic_dispute",
        "sic_resolve",
        "sic_refund",
        "sic_cancel",
    }
)

#: All known tool names (union of the two sets above).
ALL_KNOWN_TOOLS: frozenset[str] = READ_ONLY_TOOLS | MUTATING_TOOLS

# Sanity-check: must be exactly 15.
assert len(ALL_KNOWN_TOOLS) == 15, (
    f"Expected 15 known tools, got {len(ALL_KNOWN_TOOLS)}"
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_USDC_BASE_UNITS: int = 1_000_000  # 1 USDC = 1_000_000 base units
_DEFAULT_MAX_USDC: float = 5.0

# Regex that matches a raw 64-hex private key (with or without 0x prefix).
# We match word-boundaries so we don't mangle hex addresses that are shorter.
_PRIVKEY_RE = re.compile(r"\b(0x)?[0-9a-fA-F]{64}\b")

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class GuardError(ValueError):
    """Raised when a guard rejects a tool call.

    Attributes
    ----------
    tool_name : str
        The MCP tool name that was blocked.
    reason : str
        Human-readable explanation (safe to surface to the LLM).
    """

    def __init__(self, tool_name: str, reason: str) -> None:
        self.tool_name = tool_name
        self.reason = reason
        super().__init__(f"[sic-guard] {tool_name}: {reason}")


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------


def redact(value: str) -> str:
    """Replace any 64-hex private key in *value* with ``[REDACTED]``.

    Safe to call on arbitrary strings before logging or returning to the LLM.
    Does not raise; returns the original string unchanged if no key is found.

    Examples
    --------
    >>> redact("key=0xabcd" + "ef" * 30)
    'key=[REDACTED]'
    >>> redact("normal text")
    'normal text'
    """
    return _PRIVKEY_RE.sub("[REDACTED]", value)


def _max_usdc() -> float:
    """Read SIC_MCP_MAX_TASK_USDC from env, defaulting to 5.0."""
    raw = os.environ.get("SIC_MCP_MAX_TASK_USDC", "")
    try:
        return float(raw) if raw.strip() else _DEFAULT_MAX_USDC
    except ValueError:
        return _DEFAULT_MAX_USDC


def _writes_allowed() -> bool:
    """Return True iff SIC_MCP_ALLOW_WRITES is set to 'true' (case-insensitive)."""
    return os.environ.get("SIC_MCP_ALLOW_WRITES", "").strip().lower() == "true"


def _extract_amount_usdc(arguments: dict[str, Any]) -> float | None:
    """Extract the `amount` field from *arguments* and convert to USDC float.

    The sic-escrow-mcp protocol uses integer base units (1 USDC = 1_000_000).
    Returns None if no `amount` key is present or if the value is not numeric.
    """
    raw = arguments.get("amount")
    if raw is None:
        return None
    try:
        base_units = int(raw)
    except (TypeError, ValueError):
        return None
    return base_units / _USDC_BASE_UNITS


# ---------------------------------------------------------------------------
# Core guard function
# ---------------------------------------------------------------------------


def check_call(tool_name: str, arguments: dict[str, Any]) -> None:
    """Validate a proposed MCP tool call against all safety rules.

    Raises
    ------
    GuardError
        If any rule is violated.  The exception message is safe to surface to
        the LLM (it never contains private key material).

    Rules (in order)
    ----------------
    1. Unknown tool name → deny.
    2. Mutating tool without SIC_MCP_ALLOW_WRITES=true → deny.
    3. Amount over SIC_MCP_MAX_TASK_USDC cap → deny.
    """
    # Rule 1 — unknown tool
    if tool_name not in ALL_KNOWN_TOOLS:
        raise GuardError(
            tool_name,
            f"unknown tool '{tool_name}'; only the 15 sic-escrow-mcp tools are permitted.",
        )

    # Rule 2 — write guard
    if tool_name in MUTATING_TOOLS and not _writes_allowed():
        raise GuardError(
            tool_name,
            "mutating tool blocked; set SIC_MCP_ALLOW_WRITES=true to enable writes.",
        )

    # Rule 3 — amount cap
    amount_usdc = _extract_amount_usdc(arguments)
    if amount_usdc is not None:
        cap = _max_usdc()
        if amount_usdc > cap:
            raise GuardError(
                tool_name,
                f"amount {amount_usdc:.6f} USDC exceeds cap of {cap:.6f} USDC "
                f"(set SIC_MCP_MAX_TASK_USDC to raise the limit).",
            )
