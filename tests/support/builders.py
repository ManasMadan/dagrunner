"""Builders for DTOs with sensible values, so a test only names what it cares about."""

from dataclasses import replace

from core.types import TenantId
from modules.retry import RetrySettings
from modules.runs import NewRun, Trigger
from modules.workflows import (
    NodeConcurrency,
    NodeSettings,
    Resources,
    RunConcurrency,
    ScheduleEntry,
    WorkflowSnapshot,
)

RETRY = RetrySettings(max_attempts=3, initial_delay_s=1.0, backoff_factor=2.0, max_delay_s=60.0)

NEW_RUN = NewRun(
    workflow_name="wf",
    workflow_version=1,
    tenant_id=TenantId("a"),
    input={"ticket": 1},
    idempotency_key=None,
    request_hash=None,
    trigger=Trigger.API,
    schedule_name=None,
    schedule_fire_at=None,
    traceparent=None,
)

SNAPSHOT = WorkflowSnapshot(
    name="wf",
    version=1,
    description="A workflow for tests.",
    entry_nodes=("a",),
    nodes={
        "a": NodeSettings("a", "1c0.5m", None, RETRY, 300.0, None),
        "slot": NodeSettings(
            "slot",
            "2c2m",
            Resources(cpu_millis=500, memory_bytes=268435456),
            RETRY,
            120.0,
            NodeConcurrency(max=2, per_tenant_max=1, per_tenant_overrides={TenantId("b"): 2}),
        ),
    },
    concurrency=RunConcurrency(max_runs=5, per_tenant_max_runs=None, per_tenant_overrides={}),
    schedules=(ScheduleEntry("nightly", "0 2 * * *", TenantId("a"), {"full": True}),),
    graph_hash="g" * 64,
    content_hash="c" * 64,
)


def new_run(**overrides: object) -> NewRun:
    """Return a `NewRun` for workflow `wf`, tenant `a`, from the API, with `overrides` applied."""
    return replace(NEW_RUN, **overrides)


def snapshot(**overrides: object) -> WorkflowSnapshot:
    """Return a snapshot of workflow `wf` version 1 with `overrides` applied."""
    return replace(SNAPSHOT, **overrides)
