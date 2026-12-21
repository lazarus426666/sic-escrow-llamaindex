"""
sic_llamaindex — LlamaIndex integration for sic-escrow-mcp.

Public API
----------
build_sic_tools       : async factory → list[FunctionTool] with sync + async callables
build_sic_async_tools : async factory → list[FunctionTool] with sync + async callables
build_sic_agent       : sync factory  → ReActAgent (or shim)
SicToolSpec           : BaseToolSpec-compatible role-scoped tool export
GuardError            : raised when a guard rejects a call
redact                : strip private keys from strings
"""

from sic_llamaindex.agent import build_sic_agent
from sic_llamaindex.guards import GuardError, redact
from sic_llamaindex.mcp_spec import SicMcpToolSpec
from sic_llamaindex.spec import SicToolSpec
from sic_llamaindex.tools import build_sic_async_tools, build_sic_tools

__all__ = [
    "build_sic_tools",
    "build_sic_async_tools",
    "build_sic_agent",
    "SicToolSpec",
    "SicMcpToolSpec",
    "GuardError",
    "redact",
]

__version__ = "0.1.0"
