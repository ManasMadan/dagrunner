"""The platform every process shares, built from settings on a real Postgres and RabbitMQ."""

import pytest
from sqlalchemy import text

from apps.platform import Platform
from core.errors import BaseError
from core.types import TenantId
from modules.runs import Finished, NodeFailed, Paused, Run, RunState, SubmitRequest

pytestmark = pytest.mark.integration


def test_the_operations_are_wired_to_each_other(platform: Platform) -> None:
    """A submit is admitted and dispatched, and a claimed segment completes the run."""
    request = SubmitRequest("linear", None, TenantId("a"), {"ran": []}, None, None)
    run = platform.submit.execute(request).run
    assert platform.producer.depth("runs.1c0.5m") == 1
    claimed = platform.claim.execute(run.id, "w1", "1c0.5m")
    assert claimed is not None
    assert platform.heartbeat.execute(run.id, claimed.segment).status == "owned"
    done = platform.complete.execute(run.id, claimed.segment, Finished({"ran": ["a"]}))
    assert done is not None
    assert (done.state, done.result) == (RunState.SUCCEEDED, {"ran": ["a"]})


def test_the_engine_carries_the_settings_timeouts(platform: Platform) -> None:
    """Every process's statements are bounded by the statement and lock timeouts it is set to."""
    with platform.engine.connect() as connection:
        limits = [
            connection.execute(text(f"SHOW {name}")).scalar_one()
            for name in ("statement_timeout", "lock_timeout")
        ]
    assert limits == ["30s", "10s"]


def submit(platform: Platform, workflow: str) -> Run:
    """Submit a run of `workflow` for tenant `a`; it is admitted and dispatched if it fits."""
    request = SubmitRequest(workflow, None, TenantId("a"), {"ran": []}, None, None)
    return platform.submit.execute(request).run


def read(platform: Platform, run: Run) -> Run:
    """The run as it is now."""
    with platform.uow_factory() as uow:
        found = uow.runs.get(run.id)
    assert found is not None
    return found


def test_after_an_approve_the_run_is_dispatched(platform: Platform) -> None:
    """The decision makes the run ready, and the platform's dispatch sends it to its pool."""
    run = submit(platform, "gated")
    claimed = platform.claim.execute(run.id, "w1", "1c0.5m")
    assert claimed is not None
    paused = platform.complete.execute(run.id, claimed.segment, Paused("gate", {"q": 1}))
    assert paused is not None
    assert paused.state is RunState.AWAITING_APPROVAL
    queued = platform.producer.depth("runs.1c0.5m")
    platform.decide.execute(run.id, "approve", "ana", None)
    assert read(platform, run).state is RunState.DISPATCHED
    assert platform.producer.depth("runs.1c0.5m") == queued + 1


def test_a_cancel_frees_a_slot_so_the_next_queued_run_is_admitted(platform: Platform) -> None:
    """`limited` takes two runs at a time; cancelling one lets the third in."""
    first, _, third = (submit(platform, "limited") for _ in range(3))
    assert read(platform, third).state is RunState.QUEUED
    platform.cancel.execute(first.id)
    assert read(platform, first).state is RunState.CANCELLED
    assert read(platform, third).state in {RunState.READY, RunState.DISPATCHED}


def test_a_replayed_run_is_dispatched_again(platform: Platform) -> None:
    """Replay makes a failed run ready, and the platform's dispatch sends it to its pool."""
    run = submit(platform, "linear")
    claimed = platform.claim.execute(run.id, "w1", "1c0.5m")
    assert claimed is not None
    failed = NodeFailed("a", BaseError("no", permanent=True))
    assert platform.complete.execute(run.id, claimed.segment, failed) is not None
    assert read(platform, run).state is RunState.FAILED
    platform.replay.execute(run.id)
    assert read(platform, run).state is RunState.DISPATCHED
