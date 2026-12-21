import pytest

from sic_llamaindex.guards import ALL_KNOWN_TOOLS, MUTATING_TOOLS
from sic_llamaindex.roles import (
    ARBITER_TOOL_NAMES,
    OBSERVER_TOOL_NAMES,
    POSTER_TOOL_NAMES,
    READ_ONLY_TOOL_NAMES,
    ROLE_TOOL_ALLOWLISTS,
    WORKER_TOOL_NAMES,
    arbiter_tools,
    observer_tools,
    poster_tools,
    worker_tools,
)
from sic_llamaindex.testing import make_session


ROLE_BUILDERS = {
    "poster": (poster_tools, POSTER_TOOL_NAMES),
    "worker": (worker_tools, WORKER_TOOL_NAMES),
    "arbiter": (arbiter_tools, ARBITER_TOOL_NAMES),
    "observer": (observer_tools, OBSERVER_TOOL_NAMES),
}

EXPECTED_WRITE_ACCESS = {
    "poster": {
        "sic_post_task",
        "sic_assign_worker",
        "sic_accept",
        "sic_finalize",
        "sic_dispute",
        "sic_refund",
        "sic_cancel",
    },
    "worker": {"sic_claim", "sic_submit"},
    "arbiter": {"sic_resolve"},
    "observer": set(),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("role", sorted(ROLE_BUILDERS))
async def test_each_builder_exposes_exact_allowlist(role):
    builder, expected = ROLE_BUILDERS[role]
    tools = await builder(session_factory=make_session)
    names = {tool.metadata.name for tool in tools}
    assert names == set(expected)
    assert names == set(ROLE_TOOL_ALLOWLISTS[role])


def test_union_covers_all_15_tools_once_allowlists_combined():
    union = set().union(*ROLE_TOOL_ALLOWLISTS.values())
    assert union == set(ALL_KNOWN_TOOLS)
    assert READ_ONLY_TOOL_NAMES == OBSERVER_TOOL_NAMES


def test_no_builder_leaks_unexpected_write_tools():
    for role, allowed in ROLE_TOOL_ALLOWLISTS.items():
        assert set(allowed) & set(MUTATING_TOOLS) == EXPECTED_WRITE_ACCESS[role]

    assert set(OBSERVER_TOOL_NAMES).isdisjoint(MUTATING_TOOLS)
