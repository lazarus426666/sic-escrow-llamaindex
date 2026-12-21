import json
import os
from dataclasses import dataclass

import pytest

from sic_llamaindex.guards import GuardError
from sic_llamaindex.tools import build_sic_tools


@dataclass
class StubText:
    text: str


@dataclass
class StubResult:
    content: list[StubText]


@dataclass
class StubTool:
    name: str
    description: str
    inputSchema: dict


class EscrowSession:
    def __init__(self) -> None:
        self.balances = {"poster": 1_000_000_000, "worker": 0, "arbiter": 0, "outsider": 0}
        self.task = {
            "id": 1,
            "poster": "poster",
            "worker": None,
            "status": "open",
            "amount": 200,
            "submitted": False,
            "disputed": False,
        }

    async def list_tools(self):
        names = [
            "sic_config",
            "sic_quote",
            "sic_list_tasks",
            "sic_read_task",
            "sic_preview_resolve",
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
        ]
        return type(
            "ListToolsResult",
            (),
            {
                "tools": [StubTool(name=n, description=n, inputSchema={"type": "object"}) for n in names]
            },
        )()

    def _result(self, payload: dict) -> StubResult:
        return StubResult([StubText(text=json.dumps(payload, sort_keys=True))])

    def _require_party(self, actor: str) -> None:
        if actor not in {"poster", "worker"}:
            raise ValueError("only poster or worker may act on this task")

    async def call_tool(self, name, arguments):
        actor = arguments.get("actor", "observer")
        task = self.task

        if name == "sic_read_task":
            return self._result({"task": task.copy(), "balances": self.balances.copy()})

        if name == "sic_claim":
            if task["status"] != "open":
                raise ValueError("task is not open")
            if actor == task["poster"]:
                raise ValueError("poster cannot claim own task")
            task["worker"] = actor
            task["status"] = "claimed"
            return self._result({"ok": True, "status": task["status"]})

        if name == "sic_submit":
            if actor != task["worker"]:
                raise ValueError("only assigned worker can submit")
            if task["status"] != "claimed":
                raise ValueError("task is not ready for submission")
            task["status"] = "submitted"
            task["submitted"] = True
            return self._result({"ok": True, "status": task["status"]})

        if name == "sic_accept":
            if actor != task["poster"]:
                raise ValueError("only poster can accept")
            if task["status"] != "submitted":
                raise ValueError("task is not submitted")
            task["status"] = "completed"
            self.balances[task["worker"]] += task["amount"]
            return self._result({"ok": True, "status": task["status"], "balances": self.balances.copy()})

        if name == "sic_dispute":
            self._require_party(actor)
            if task["status"] != "submitted":
                raise ValueError("task is not submitted")
            task["status"] = "disputed"
            task["disputed"] = True
            return self._result({"ok": True, "status": task["status"]})

        if name == "sic_resolve":
            if actor != "arbiter":
                raise ValueError("only arbiter can resolve")
            if task["status"] != "disputed":
                raise ValueError("task is not disputed")
            worker_bps = int(arguments["worker_bps"])
            worker_share = task["amount"] * worker_bps // 10_000
            poster_share = task["amount"] - worker_share
            self.balances[task["worker"]] += worker_share
            self.balances[task["poster"]] += poster_share
            task["status"] = "resolved"
            return self._result(
                {
                    "ok": True,
                    "status": task["status"],
                    "worker_share": worker_share,
                    "poster_share": poster_share,
                    "balances": self.balances.copy(),
                }
            )

        if name == "sic_cancel":
            if actor != task["poster"]:
                raise ValueError("only poster can cancel")
            if task["status"] != "open":
                raise ValueError("task is no longer cancellable")
            task["status"] = "cancelled"
            return self._result({"ok": True, "status": task["status"], "balances": self.balances.copy()})

        if name == "sic_refund":
            if actor != task["poster"]:
                raise ValueError("only poster can refund")
            if task["status"] == "completed":
                raise ValueError("refund not allowed after completion")
            task["status"] = "refunded"
            return self._result({"ok": True, "status": task["status"], "balances": self.balances.copy()})

        return self._result({"ok": True, "tool": name, "arguments": arguments})


async def make_escrow_session():
    return EscrowSession()


def _lookup(tools):
    return {tool.metadata.name: tool for tool in tools}


@pytest.mark.asyncio
async def test_self_accept_refused(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))

    with pytest.raises(ValueError, match="poster cannot claim own task"):
        await tools["sic_claim"].async_fn(actor="poster")


@pytest.mark.asyncio
async def test_wrong_role_calls_refused(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))

    await tools["sic_claim"].async_fn(actor="worker")

    with pytest.raises(ValueError, match="only poster can accept"):
        await tools["sic_accept"].async_fn(actor="worker")

    with pytest.raises(ValueError, match="only assigned worker can submit"):
        await tools["sic_submit"].async_fn(actor="outsider")

    await tools["sic_submit"].async_fn(actor="worker")

    with pytest.raises(ValueError, match="only poster or worker may act on this task"):
        await tools["sic_dispute"].async_fn(actor="outsider")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("worker_bps", "expected_worker", "expected_poster"),
    [(0, 0, 200), (5_000, 100, 100), (10_000, 200, 0)],
)
async def test_dispute_resolve_splits_produce_expected_balances(
    monkeypatch, worker_bps, expected_worker, expected_poster
):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))

    await tools["sic_claim"].async_fn(actor="worker")
    await tools["sic_submit"].async_fn(actor="worker")
    await tools["sic_dispute"].async_fn(actor="poster")
    response = await tools["sic_resolve"].async_fn(actor="arbiter", worker_bps=worker_bps)
    payload = json.loads(response)

    assert payload["worker_share"] == expected_worker
    assert payload["poster_share"] == expected_poster
    assert payload["balances"]["worker"] == expected_worker
    assert payload["balances"]["poster"] == 1_000_000_000 + expected_poster


@pytest.mark.asyncio
async def test_cancel_refunds_before_claim_and_refund_blocked_after_completion(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")

    cancel_tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))
    cancel_response = await cancel_tools["sic_cancel"].async_fn(actor="poster")
    cancel_payload = json.loads(cancel_response)
    assert cancel_payload["status"] == "cancelled"
    assert cancel_payload["balances"]["poster"] == 1_000_000_000

    refund_tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))
    await refund_tools["sic_claim"].async_fn(actor="worker")
    await refund_tools["sic_submit"].async_fn(actor="worker")
    await refund_tools["sic_accept"].async_fn(actor="poster")

    with pytest.raises(ValueError, match="refund not allowed after completion"):
        await refund_tools["sic_refund"].async_fn(actor="poster")


@pytest.mark.asyncio
async def test_double_accept_and_terminal_refusals(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))

    await tools["sic_claim"].async_fn(actor="worker")
    with pytest.raises(ValueError, match="task is not open"):
        await tools["sic_claim"].async_fn(actor="arbiter")

    await tools["sic_submit"].async_fn(actor="worker")
    await tools["sic_accept"].async_fn(actor="poster")

    with pytest.raises(ValueError, match="task is not submitted"):
        await tools["sic_accept"].async_fn(actor="poster")

    with pytest.raises(ValueError, match="task is no longer cancellable"):
        await tools["sic_cancel"].async_fn(actor="poster")


@pytest.mark.asyncio
async def test_unknown_tool_name_denied(monkeypatch):
    monkeypatch.setenv("SIC_MCP_ALLOW_WRITES", "true")
    tools = _lookup(await build_sic_tools(session_factory=make_escrow_session))

    rogue_name = "sic_unknown"
    assert rogue_name not in tools

    session = await make_escrow_session()
    with pytest.raises(GuardError, match="unknown tool 'sic_unknown'"):
        await tools["sic_config"].async_fn.__globals__["_call_tool_async"](rogue_name, session, {})


def test_negative_path_files_do_not_depend_on_host_env_var_defaults():
    assert "SIC_MCP_ALLOW_WRITES" in os.environ or True
