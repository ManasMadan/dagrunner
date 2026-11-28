"""Turn a settings file and a graph's shape into the immutable snapshot stored at registration."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, replace

from croniter import croniter

from core.types import JsonObject, TenantId
from modules.retry import RetrySettings
from modules.workflows.dto.graph_shape_dto import GraphShape
from modules.workflows.dto.node_concurrency_dto import NodeConcurrency
from modules.workflows.dto.node_defaults_dto import NodeDefaults
from modules.workflows.dto.node_settings_dto import NodeSettings
from modules.workflows.dto.pool_dto import Pool
from modules.workflows.dto.resources_dto import Resources
from modules.workflows.dto.run_concurrency_dto import RunConcurrency
from modules.workflows.dto.schedule_entry_dto import ScheduleEntry
from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.errors import RegistrationError, StepRuleViolation
from modules.workflows.schemas.defaults_file import DefaultsFile
from modules.workflows.schemas.node_concurrency_file import NodeConcurrencyFile
from modules.workflows.schemas.node_file import NodeFile
from modules.workflows.schemas.retry_file import RetryFile
from modules.workflows.schemas.run_concurrency_file import RunConcurrencyFile
from modules.workflows.schemas.schedule_file import ScheduleFile
from modules.workflows.schemas.workflow_file import WorkflowFile
from modules.workflows.services.check_input import input_problems
from modules.workflows.services.pool_for_step import pool_for_step

CRON_FIELDS = 5


def build_snapshot(
    file: WorkflowFile, shape: GraphShape, pools: Mapping[str, Pool], defaults: NodeDefaults
) -> WorkflowSnapshot:
    """Resolve every node's settings and check the file against the graph and the pools.

    Raises `RegistrationError` with one of the codes `unknown_node`, `no_pool`, `unknown_pool`,
    `resources_exceed_pool`, `duplicate_schedule`, `invalid_cron`, `invalid_schedule_input`,
    `step_spans_pools` or `limited_node_not_alone`.
    """
    unknown = sorted(set(file.nodes) - set(shape.nodes))
    if unknown:
        raise RegistrationError("unknown_node", f"the graph has no node named {unknown}")
    file_defaults = file.defaults or DefaultsFile()
    nodes = {
        name: _node(name, file.nodes.get(name) or NodeFile(), file_defaults, defaults, pools)
        for name in shape.nodes
    }
    snapshot = WorkflowSnapshot(
        name=file.name,
        version=file.version,
        description=file.description,
        entry_nodes=shape.entry_nodes,
        nodes=nodes,
        concurrency=_run_concurrency(file.concurrency),
        schedules=_schedules(file.schedules, shape.input_schema),
        input_schema=shape.input_schema,
        graph_hash=shape.graph_hash,
        content_hash="",
    )
    try:
        pool_for_step(snapshot, snapshot.entry_nodes)
    except StepRuleViolation as exc:
        raise RegistrationError(exc.code, f"entry nodes: {exc.detail}") from exc
    return replace(snapshot, content_hash=_content_hash(snapshot))


def _node(
    name: str,
    own: NodeFile,
    file_defaults: DefaultsFile,
    defaults: NodeDefaults,
    pools: Mapping[str, Pool],
) -> NodeSettings:
    """Resolve one node: its own entry first, then the file's defaults, then the platform's."""
    runs_on = own.runs_on or file_defaults.runs_on
    if runs_on is None:
        raise RegistrationError("no_pool", f"node {name!r} has no runs_on and no default one")
    pool = pools.get(runs_on)
    if pool is None:
        raise RegistrationError("unknown_pool", f"node {name!r} runs on unknown pool {runs_on!r}")
    asked = own.resources or file_defaults.resources
    resources = None if asked is None else Resources(asked.cpu, asked.memory)
    if resources and (
        resources.cpu_millis > pool.cpu_millis or resources.memory_bytes > pool.memory_bytes
    ):
        message = f"node {name!r} asks for {resources}, more than one {runs_on} worker has"
        raise RegistrationError("resources_exceed_pool", message)
    return NodeSettings(
        name=name,
        runs_on=runs_on,
        resources=resources,
        retry=_retry(own.retry or RetryFile(), file_defaults.retry or RetryFile(), defaults.retry),
        timeout_s=_first((own.timeout, file_defaults.timeout), defaults.timeout_s),
        concurrency=_node_concurrency(own.concurrency),
    )


def _first[T](values: Iterable[T | None], fallback: T) -> T:
    """Return the first value that is set, else the fallback."""
    return next((value for value in values if value is not None), fallback)


def _retry(own: RetryFile, file_default: RetryFile, platform: RetrySettings) -> RetrySettings:
    """Resolve retry settings field by field, so a node can change one field and keep the rest."""
    return RetrySettings(
        max_attempts=_first((own.max_attempts, file_default.max_attempts), platform.max_attempts),
        initial_delay_s=_first(
            (own.initial_delay, file_default.initial_delay), platform.initial_delay_s
        ),
        backoff_factor=_first(
            (own.backoff_factor, file_default.backoff_factor), platform.backoff_factor
        ),
        max_delay_s=_first((own.max_delay, file_default.max_delay), platform.max_delay_s),
    )


def _node_concurrency(file: NodeConcurrencyFile | None) -> NodeConcurrency | None:
    """Turn a node's concurrency block into its value; no block means no limit."""
    if file is None:
        return None
    if file.per_tenant is None:
        return NodeConcurrency(file.max, None, {})
    overrides = {TenantId(tenant): limit for tenant, limit in file.per_tenant.overrides.items()}
    return NodeConcurrency(file.max, file.per_tenant.max, overrides)


def _run_concurrency(file: RunConcurrencyFile | None) -> RunConcurrency | None:
    """Turn the workflow's concurrency block into its value; no block means no limit."""
    if file is None:
        return None
    if file.per_tenant is None:
        return RunConcurrency(file.max_runs, None, {})
    overrides = {TenantId(tenant): limit for tenant, limit in file.per_tenant.overrides.items()}
    return RunConcurrency(file.max_runs, file.per_tenant.max_runs, overrides)


def _schedules(
    files: tuple[ScheduleFile, ...], input_schema: JsonObject | None
) -> tuple[ScheduleEntry, ...]:
    """Check the schedule names are unique, each cron has five valid fields and fires (UTC),
    and each input fits the graph's input schema.

    A schedule's input is checked here rather than when it fires: a run the scheduler starts
    has no caller to refuse, so a bad input would only show up as a failed run every tick.
    """
    repeated = sorted(name for name, n in Counter(s.name for s in files).items() if n > 1)
    if repeated:
        raise RegistrationError("duplicate_schedule", f"schedule names used twice: {repeated}")
    for schedule in files:
        _check_cron(schedule.name, schedule.cron)
        problems = [] if input_schema is None else input_problems(input_schema, schedule.input)
        if problems:
            message = (
                f"schedule {schedule.name!r} has an input that does not fit: {'; '.join(problems)}"
            )
            raise RegistrationError("invalid_schedule_input", message)
    return tuple(ScheduleEntry(s.name, s.cron, TenantId(s.tenant_id), s.input) for s in files)


def _check_cron(name: str, cron: str) -> None:
    """Refuse a cron that is not five valid fields, or that can never fire (`0 0 30 2 *`).

    croniter's strict check refuses a day of the month that none of the named months has, which
    is exactly a cron that never fires; 29 February still passes, since leap years have it.
    """
    if len(cron.split()) != CRON_FIELDS or not croniter.is_valid(cron):
        message = f"schedule {name!r} has cron {cron!r}; write five fields, in UTC"
        raise RegistrationError("invalid_cron", message)
    if not croniter.is_valid(cron, strict=True):
        message = f"schedule {name!r} has cron {cron!r}, which never fires"
        raise RegistrationError("invalid_cron", message)


def _content_hash(snapshot: WorkflowSnapshot) -> str:
    """Return the SHA-256 of the resolved settings as canonical JSON."""
    text = json.dumps(asdict(snapshot), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()
