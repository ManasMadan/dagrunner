"""The submit operation: start a run of a workflow, at most once per idempotency key."""

import hashlib
import json
from collections.abc import Callable

from core.logging import setup_logger
from modules.runs.dto.new_run_dto import NewRun
from modules.runs.dto.run_dto import Run
from modules.runs.dto.submit_request_dto import SubmitRequest
from modules.runs.dto.submit_result_dto import SubmitResult
from modules.runs.enums.trigger import Trigger
from modules.runs.errors.duplicate_idempotency_key_error import DuplicateIdempotencyKey
from modules.runs.errors.idempotency_conflict_error import IdempotencyConflict
from modules.runs.protocols.runs_unit_of_work_protocol import (
    RunsUnitOfWork,
    RunsUnitOfWorkFactory,
)
from modules.runs.services.run_creator import RunCreator
from modules.workflows import UnknownVersion, UnknownWorkflow, WorkflowSnapshot, check_input

logger = setup_logger(__name__)


class SubmitRun:
    """Creates a `queued` run on a pinned workflow version, then asks for it to be admitted.

    A repeat of an idempotent request returns the first run (spec section 6, point 24).
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        creator: RunCreator,
        admit: Callable[..., object],
    ) -> None:
        """Keep the transaction source, the run creator and the admit call (`AdmitRuns`)."""
        self._uow_factory = uow_factory
        self._creator = creator
        self._admit = admit

    def execute(self, request: SubmitRequest) -> SubmitResult:
        """Submit `request`.

        Raises `UnknownWorkflow` or `UnknownVersion`, `InvalidInput` when the input does not
        fit the version's input schema, and `IdempotencyConflict` when the key was used for a
        different request. Admission is asked for only after the commit, and
        only for a new run.
        """
        try:
            result = self._submit(request)
        except DuplicateIdempotencyKey:
            # A racing submit with the same key committed between my lookup and my insert.
            # The unique index decided; going again finds its run and compares the requests.
            # That is safe: my insert waited on the index until the winner's transaction ended,
            # so the violation only arrives once the winner's row is committed and visible.
            result = self._submit(request)
        # One line per accepted submit, a repeat included, so the logs name the run a request
        # got without anyone reading the database.
        run = result.run
        logger.info(
            "run_submitted",
            run_id=str(run.id),
            workflow=run.workflow_name,
            version=run.workflow_version,
            tenant_id=str(run.tenant_id),
            repeat=result.replayed,
        )
        return result

    def _submit(self, request: SubmitRequest) -> SubmitResult:
        """Look the key up and create the run if it is new, in one transaction."""
        request_hash = hash_of(request)
        with self._uow_factory() as uow:
            snapshot = resolve(uow, request.workflow, request.version)
            if request.idempotency_key is not None:
                earlier = uow.runs.find_by_key(request.tenant_id, request.idempotency_key)
                if earlier is not None:
                    return replayed(earlier, request.idempotency_key, request_hash)
            # After the repeat check, so a repeat still answers with its first run even if a
            # newer version with a stricter input has been loaded since.
            check_input(snapshot, request.input)
            run = self._creator.create(uow, new_run(request, snapshot, request_hash))
            uow.commit()
        # A lost admission is made good by the scheduler's backup job (spec section 15), so a
        # failure here must not turn a committed run into an error for the caller.
        try:
            self._admit(run.workflow_name)
        except Exception:
            logger.exception("admit_after_submit_failed", run_id=str(run.id))
        return SubmitResult(run, replayed=False)


def resolve(uow: RunsUnitOfWork, workflow: str, version: int | None) -> WorkflowSnapshot:
    """Return the named version, or the latest when none is named."""
    latest = uow.workflows.latest(workflow)
    if latest is None:
        raise UnknownWorkflow(workflow)
    if version is None:
        return latest
    pinned = uow.workflows.get(workflow, version)
    if pinned is None:
        raise UnknownVersion(workflow, version)
    return pinned


def replayed(earlier: Run, key: str, request_hash: str) -> SubmitResult:
    """Return the earlier run when it was made by the same request; else it is a conflict."""
    if earlier.request_hash != request_hash:
        raise IdempotencyConflict(key)
    return SubmitResult(earlier, replayed=True)


def new_run(request: SubmitRequest, snapshot: WorkflowSnapshot, request_hash: str) -> NewRun:
    """The run to create for an API request, pinned to `snapshot`."""
    return NewRun(
        workflow_name=snapshot.name,
        workflow_version=snapshot.version,
        tenant_id=request.tenant_id,
        input=request.input,
        idempotency_key=request.idempotency_key,
        request_hash=request_hash,
        trigger=Trigger.API,
        schedule_name=None,
        schedule_fire_at=None,
        traceparent=request.traceparent,
        segment_nodes=snapshot.entry_nodes,
    )


def hash_of(request: SubmitRequest) -> str:
    """The SHA-256 of the workflow, the version as sent and the input, as canonical JSON.

    The version is taken as sent, not as resolved: a repeat that named no version must still
    match after a newer version is loaded.
    """
    body = {"workflow": request.workflow, "version": request.version, "input": request.input}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
