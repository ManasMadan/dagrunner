"""The four limit rules: which limit applies to a run, under which key and with which value."""

from dataclasses import replace

import pytest

from core.types import TenantId
from modules.dispatch import (
    LimitDemand,
    LimitRule,
    NodeLimit,
    NodeTenantLimit,
    WorkflowLimit,
    WorkflowTenantLimit,
)
from modules.runs import Run
from modules.workflows import NodeConcurrency, RunConcurrency
from tests.support.builders import SNAPSHOT as BASE
from tests.support.builders import run, snapshot

TENANT = TenantId("7f3c1e0a")
SEND = NodeConcurrency(max=4, per_tenant_max=2, per_tenant_overrides={TENANT: 3})
# The settings example of spec section 7: limits on the workflow and on `send`, none on `draft`.
SNAP = snapshot(
    name="ticket_triage",
    concurrency=RunConcurrency(
        max_runs=20, per_tenant_max_runs=5, per_tenant_overrides={TENANT: 15}
    ),
    nodes={
        "draft": replace(BASE.nodes["a"], name="draft"),
        "send": replace(BASE.nodes["a"], name="send", concurrency=SEND),
    },
)


def run_for(tenant: str) -> Run:
    """A run of the example workflow for `tenant`."""
    return run(workflow_name="ticket_triage", tenant_id=TenantId(tenant))


def run_at(*nodes: str, tenant: str = "someone") -> Run:
    """A run of the example workflow whose segment starts at `nodes`."""
    return replace(run_for(tenant), segment_nodes=nodes)


def test_workflow_limit() -> None:
    """The workflow limit counts every tenant's runs under the workflow's key."""
    assert WorkflowLimit().demand(run_for("x"), SNAP) == LimitDemand(
        "wf:ticket_triage", 20, "ticket_triage", None, None
    )
    assert WorkflowLimit().demand(run_for("x"), replace(SNAP, concurrency=None)) is None
    only_tenants = RunConcurrency(max_runs=None, per_tenant_max_runs=5, per_tenant_overrides={})
    assert WorkflowLimit().demand(run_for("x"), replace(SNAP, concurrency=only_tenants)) is None


def test_a_tenant_limit_uses_that_tenants_override() -> None:
    """A tenant with an override gets it; every other tenant gets the default."""
    assert WorkflowTenantLimit().demand(run_for("7f3c1e0a"), SNAP) == LimitDemand(
        "wf:ticket_triage:tenant:7f3c1e0a", 15, "ticket_triage", None, TENANT
    )
    other = WorkflowTenantLimit().demand(run_for("someone"), SNAP)
    assert other is not None
    assert other.limit == 5


def test_an_override_applies_even_with_no_default() -> None:
    """With only an override, the overridden tenant is limited and nobody else is."""
    only_override = RunConcurrency(
        max_runs=None, per_tenant_max_runs=None, per_tenant_overrides={TENANT: 1}
    )
    snap = replace(SNAP, concurrency=only_override)
    limited = WorkflowTenantLimit().demand(run_for("7f3c1e0a"), snap)
    assert limited is not None
    assert limited.limit == 1
    assert WorkflowTenantLimit().demand(run_for("someone"), snap) is None
    assert WorkflowTenantLimit().demand(run_for("someone"), replace(SNAP, concurrency=None)) is None


def test_node_limits_apply_only_to_a_segment_that_starts_at_that_node() -> None:
    """A node limit applies to a segment of exactly that node, and only when it has a limit."""
    assert NodeLimit().demand(run_at("send"), SNAP) == LimitDemand(
        "node:ticket_triage:send", 4, "ticket_triage", "send", None
    )
    assert NodeLimit().demand(run_at("draft"), SNAP) is None
    tenant = NodeTenantLimit().demand(run_at("send", tenant="7f3c1e0a"), SNAP)
    assert tenant == LimitDemand(
        "node:ticket_triage:send:tenant:7f3c1e0a", 3, "ticket_triage", "send", TENANT
    )
    other = NodeTenantLimit().demand(run_at("send"), SNAP)
    assert other is not None
    assert other.limit == 2


@pytest.mark.parametrize("rule", [NodeLimit(), NodeTenantLimit()])
@pytest.mark.parametrize("nodes", [(), ("draft", "send"), ("draft",)])
def test_a_node_rule_ignores_a_segment_that_is_not_one_limited_node(
    rule: LimitRule, nodes: tuple[str, ...]
) -> None:
    """No segment yet, a segment of several nodes, or a node with no limit: no node limit."""
    assert rule.demand(run_at(*nodes), SNAP) is None


def test_a_node_rule_ignores_a_limit_it_does_not_count() -> None:
    """A node with only a tenant limit has no node limit, and the reverse."""
    tenant_only = NodeConcurrency(max=None, per_tenant_max=2, per_tenant_overrides={})
    total_only = NodeConcurrency(max=4, per_tenant_max=None, per_tenant_overrides={})
    send = SNAP.nodes["send"]
    for concurrency, rule in ((tenant_only, NodeLimit()), (total_only, NodeTenantLimit())):
        nodes = {"send": replace(send, concurrency=concurrency)}
        assert rule.demand(run_at("send"), replace(SNAP, nodes=nodes)) is None
