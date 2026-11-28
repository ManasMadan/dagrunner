"""Putting runs where a test needs them, only by firing events through the transitioner."""

from dataclasses import replace

from apps.platform import Platform
from core.types import TenantId
from modules.runs import Run, RunCreator, RunEvent, RunUpdate
from tests.support.builders import new_run
from tests.support.platform import fake_clock
from tests.support.run_states import detail_for


def queue_run(
    platform: Platform,
    workflow: str,
    tenant: str = "a",
    traceparent: str | None = None,
    version: int = 1,
) -> Run:
    """Create a queued run and move the clock on a second, so runs queue in the order made.

    It starts at its version's entry nodes, as a submitted run does; a version with no snapshot
    keeps the builder's.
    """
    with platform.uow_factory() as uow:
        snapshot = uow.workflows.get(workflow, version)
        new = new_run(
            workflow_name=workflow,
            workflow_version=version,
            tenant_id=TenantId(tenant),
            input={"ran": []},
            traceparent=traceparent,
        )
        if snapshot is not None:
            new = replace(new, segment_nodes=snapshot.entry_nodes)
        made = RunCreator(platform.clock).create(uow, new)
        uow.commit()
    fake_clock(platform).advance(1)
    return made


def fire(platform: Platform, run: Run, event: RunEvent, update: RunUpdate | None = None) -> Run:
    """Fire one event on the run as it is now and commit."""
    with platform.uow_factory() as uow:
        now = uow.runs.get(run.id)
        if now is None:
            raise LookupError(run.id)
        moved = platform.transitioner.fire(uow, now, event, update, detail=detail_for(event))
        if moved is None:
            raise LookupError(run.id)
        uow.commit()
    return moved


def ready_at(platform: Platform, run: Run, node: str, pool: str) -> Run:
    """Take a queued run through one segment and hand it off, ready to start at `node`."""
    fire(platform, run, RunEvent.ADMIT, {"pool": "1c0.5m", "segment_nodes": ("a",)})
    fire(platform, run, RunEvent.DISPATCH)
    claimed = fire(platform, run, RunEvent.CLAIM, {"segment": run.segment + 1})
    return fire(platform, claimed, RunEvent.HAND_OFF, {"pool": pool, "segment_nodes": (node,)})


def read(platform: Platform, run: Run) -> Run:
    """Read a run back as it is now."""
    with platform.uow_factory() as uow:
        now = uow.runs.get(run.id)
    if now is None:
        raise LookupError(run.id)
    return now
