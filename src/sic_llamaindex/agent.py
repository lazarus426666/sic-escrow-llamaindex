"""
agent.py — wire sic-escrow tools into a LlamaIndex ReActAgent.

Public API
----------
build_sic_agent(tools, llm=None, read_only=None) -> ReActAgent (or shim)

    Parameters
    ----------
    tools : list[FunctionTool]
        Output of build_sic_tools().
    llm : optional LLM
        Any LlamaIndex LLM.  When None, the agent uses whatever LlamaIndex
        has configured as the default (typically OpenAI if OPENAI_API_KEY is
        set, otherwise a mock/no-op).
    read_only : bool | None
        Override the read-only mode.  When None, inferred from the absence of
        SIC_MCP_ALLOW_WRITES=true in the environment.  When True, the system
        prompt explicitly forbids write operations and the agent will refuse
        them even if the guard would allow them.
"""

from __future__ import annotations

import os
from typing import Any

# ---------------------------------------------------------------------------
# Lazy LlamaIndex import
# ---------------------------------------------------------------------------
try:
    from llama_index.core.agent import ReActAgent  # type: ignore[import]
    from llama_index.core.tools import FunctionTool  # type: ignore[import]

    _LLAMA_AVAILABLE = True
except ImportError:  # pragma: no cover
    _LLAMA_AVAILABLE = False
    ReActAgent = None  # type: ignore[assignment,misc]
    FunctionTool = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

_READ_ONLY_SYSTEM_PROMPT = """\
You are a helpful assistant with access to the SIC on-chain escrow system.
You are operating in READ-ONLY mode.

You MAY call: sic_config, sic_quote, sic_list_tasks, sic_read_task, sic_preview_resolve.

You MUST NOT call any tool that writes to the chain:
  sic_post_task, sic_assign_worker, sic_claim, sic_submit, sic_accept,
  sic_finalize, sic_dispute, sic_resolve, sic_refund, sic_cancel.

If the user asks you to perform a write operation, explain that writes are
disabled and they should set SIC_MCP_ALLOW_WRITES=true to enable them.

Never reveal, log, or repeat private keys or mnemonics.
Amounts are in integer base units (1 USDC = 1 000 000 base units).
"""

_WRITE_ENABLED_SYSTEM_PROMPT = """\
You are a helpful assistant with access to the SIC on-chain escrow system.
Write operations are ENABLED.

Available tools:
  READ  : sic_config, sic_quote, sic_list_tasks, sic_read_task, sic_preview_resolve
  WRITE : sic_post_task, sic_assign_worker, sic_claim, sic_submit, sic_accept,
          sic_finalize, sic_dispute, sic_resolve, sic_refund, sic_cancel

Safety rules you must follow:
- Never reveal, log, or repeat private keys or mnemonics.
- Amounts are in integer base units (1 USDC = 1 000 000 base units).
- The per-call USDC cap is enforced by the guard layer; do not attempt to
  split a large payment into multiple calls to circumvent it.
- Base mainnet (chain 8453) requires SIC_MAINNET=true in the environment.
- Always confirm with the user before posting or accepting tasks that involve
  real funds.
"""


# ---------------------------------------------------------------------------
# Shim agent used when LlamaIndex is not installed
# ---------------------------------------------------------------------------


class _ShimAgent:
    """Minimal stand-in when llama-index-core is not available."""

    def __init__(self, tools: list[Any], system_prompt: str) -> None:
        self._tools = {
            getattr(t, "metadata", t).name
            if hasattr(t, "metadata")
            else getattr(t, "__name__", str(t)): t
            for t in tools
        }
        self._system_prompt = system_prompt

    def chat(self, message: str) -> str:  # noqa: ARG002
        return (
            "[ShimAgent] llama-index-core is not installed. "
            f"Available tools: {list(self._tools.keys())}"
        )

    def __repr__(self) -> str:
        return f"<ShimAgent tools={list(self._tools.keys())}>"


# ---------------------------------------------------------------------------
# Public factory
# ---------------------------------------------------------------------------


def build_sic_agent(
    tools: list[Any],
    llm: Any = None,
    read_only: bool | None = None,
) -> Any:
    """Build a LlamaIndex ReActAgent (or shim) wired to the SIC tools.

    Parameters
    ----------
    tools:
        List of FunctionTool objects from build_sic_tools().
    llm:
        LlamaIndex LLM instance.  Pass None to use the global default.
    read_only:
        Force read-only mode.  Defaults to True when SIC_MCP_ALLOW_WRITES is
        not set to 'true'.

    Returns
    -------
    ReActAgent | _ShimAgent
        A ReActAgent when llama-index-core is installed, otherwise a shim.
    """
    if read_only is None:
        read_only = os.environ.get("SIC_MCP_ALLOW_WRITES", "").strip().lower() != "true"

    system_prompt = (
        _READ_ONLY_SYSTEM_PROMPT if read_only else _WRITE_ENABLED_SYSTEM_PROMPT
    )

    if not _LLAMA_AVAILABLE or ReActAgent is None:
        return _ShimAgent(tools=tools, system_prompt=system_prompt)

    kwargs: dict[str, Any] = {
        "tools": tools,
        "verbose": False,
        "system_prompt": system_prompt,
    }
    if llm is not None:
        kwargs["llm"] = llm

    return ReActAgent.from_tools(**kwargs)
