"""The interface of the runs table."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from core.types import RunId, TenantId
from modules.runs.dto.new_run_dto import NewRun
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_filter_dto import RunFilter
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_state import RunState


class RunRepository(Protocol):
    """The `runs` table. Every write that changes a state is guarded on the state it expects."""

    def insert(self, new: NewRun, run_id: RunId, now: datetime) -> Run:
        """Create a `queued` run. Raises `DuplicateIdempotencyKey` or `DuplicateScheduleTick`.

        A duplicate leaves the caller's transaction usable.
        """
        ...

    def get(self, run_id: RunId, *, for_update: bool = False) -> Run | None:
        """Read one run, locking its row when `for_update` is set."""
        ...

    def find_by_key(self, tenant_id: TenantId, key: str) -> Run | None:
        """Read the tenant's run with this idempotency key."""
        ...

    def list(self, filter: RunFilter, limit: int, cursor: RunId | None) -> Sequence[Run]:
        """List runs newest first, starting after `cursor` when one is given."""
        ...

    def transition(
        self,
        run_id: RunId,
        from_state: RunState,
        to_state: RunState,
        update: RunUpdate,
        segment: int | None,
    ) -> Run | None:
        """Move a run from `from_state` to `to_state`, also in `segment` when one is given.

        Returns None when the row was not in that state (or segment), so nothing changed.
        """
        ...

    def update_owned(self, run_id: RunId, segment: int, update: RunUpdate) -> bool:
        """Change a run only while it is `running` in `segment`. Says whether it did."""
        ...

    def select_queued(
        self, workflow_name: str, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Lock the workflow's oldest `queued` runs, skipping rows another writer holds.

        Runs are in (created_at, id) order; `after` starts the page past that pair.
        """
        ...

    def select_ready(
        self, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Lock the oldest `ready` runs, skipping rows another writer holds.

        Runs are in (created_at, id) order; `after` starts the page past that pair.
        """
        ...

    def select_due_retries(self, now: datetime, limit: int) -> Sequence[Run]:
        """Lock the `retry_wait` runs whose retry time has come, earliest first."""
        ...

    def select_stale(self, heartbeat_before: datetime, limit: int) -> Sequence[Run]:
        """Lock the `running` and `cancelling` runs whose last heartbeat is too old."""
        ...

    def select_dispatched_before(self, pool: str, before: datetime, limit: int) -> Sequence[Run]:
        """Lock the pool's runs that have been `dispatched` since before `before`."""
        ...

    def count_in_progress(self, workflow_name: str, tenant_id: TenantId | None) -> int:
        """Count the workflow's runs that hold a run slot, for one tenant or for all."""
        ...

    def count_holding_node(self, workflow_name: str, node: str, tenant_id: TenantId | None) -> int:
        """Count the workflow's runs that hold `node`'s slot, for one tenant or for all."""
        ...

    def workflows_with_queued(self) -> Sequence[str]:
        """Name every workflow that has at least one `queued` run."""
        ...

    def has_unfinished_schedule_run(self, workflow_name: str, schedule_name: str) -> bool:
        """Say whether a run from this schedule entry has not finished yet."""
        ...
