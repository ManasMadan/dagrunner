"""Builders for DTOs with sensible values, so a test only names what it cares about."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from core.types import RunId, TenantId
from modules.retry import RetrySettings
from modules.runs import NewRun, Run, RunState, Trigger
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
    segment_nodes=("a",),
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
    input_schema={"type": "object", "properties": {"ticket": {"type": "integer"}}},
    graph_hash="g" * 64,
    content_hash="c" * 64,
)


RUN = Run(
    id=RunId(UUID("01970000-0000-7000-8000-000000000001")),
    workflow_name="wf",
    workflow_version=1,
    tenant_id=TenantId("a"),
    state=RunState.QUEUED,
    input={"ticket": 1},
    result=None,
    error=None,
    idempotency_key=None,
    request_hash=None,
    trigger=Trigger.API,
    schedule_name=None,
    schedule_fire_at=None,
    pool=None,
    segment_nodes=(),
    segment=0,
    worker_id=None,
    heartbeat_at=None,
    current_nodes=(),
    step_started_at=None,
    progress=None,
    node_attempts={},
    segment_attempts=0,
    retry_at=None,
    approval_request=None,
    resume=None,
    dispatched_at=None,
    traceparent=None,
    created_at=datetime(2026, 11, 27, 9, 0, tzinfo=UTC),
    started_at=None,
    finished_at=None,
)


def run(**overrides: object) -> Run:
    """Return a queued `Run` of workflow `wf` for tenant `a`, with `overrides` applied."""
    return replace(RUN, **overrides)


def new_run(**overrides: object) -> NewRun:
    """Return a `NewRun` for workflow `wf`, tenant `a`, from the API, with `overrides` applied."""
    return replace(NEW_RUN, **overrides)


def snapshot(**overrides: object) -> WorkflowSnapshot:
    """Return a snapshot of workflow `wf` version 1 with `overrides` applied."""
    return replace(SNAPSHOT, **overrides)
