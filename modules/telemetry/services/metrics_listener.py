"""The listener that turns run events into metrics."""

from pydantic import TypeAdapter

from modules.runs import Run, RunEvent, RunsUnitOfWork, StateChange
from modules.telemetry.dto.metrics_dto import Metrics

_SECONDS = TypeAdapter(float)


class MetricsListener:
    """Counts runs created and run events, retries and queue wait (spec section 16).

    It is both a `RunCreatedListener` and a `StateChangeListener`, so the runs module reaches
    it through those protocols and never imports telemetry. It writes nothing through `uow`.
    It counts inside the transaction, so a change that later rolls back has still counted; a
    metric is a rate to watch, and the state history is the record.
    """

    def __init__(self, metrics: Metrics) -> None:
        """Record on `metrics`."""
        self._metrics = metrics

    def on_created(self, uow: RunsUnitOfWork, run: Run) -> None:
        """Count the run as submitted, by workflow and by what created it."""
        self._metrics.runs_submitted.add(
            1, {"workflow": run.workflow_name, "trigger": run.trigger.value}
        )

    def on_change(self, uow: RunsUnitOfWork, change: StateChange) -> None:
        """Count the event by name and the state it led to; a retry counts as one, and a claim
        records the queue wait.

        The state lets a dashboard show how fast runs reach each state, such as `succeeded`.
        """
        self._metrics.run_events.add(
            1, {"event": change.event.value, "to_state": change.to_state.value}
        )
        if change.event is RunEvent.SCHEDULE_RETRY:
            self._metrics.retries.add(1)
        if change.event is RunEvent.CLAIM:
            # `ClaimRun` always puts the wait in the claim's detail; a claim without one raises.
            self._metrics.queue_wait_s.record(
                _SECONDS.validate_python(change.detail["queue_wait_s"])
            )
