"""The platform every process shares: each module wired once, in the module order (spec 20).

`build_platform` builds the engine, the unit of work, the producer, the transitioner and the
operations. A process takes what it needs from the result and closes it when it stops.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Engine

from apps.postgres_unit_of_work import PostgresUnitOfWork, make_uow_factory
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_producer import RabbitProducer
from core.clock import Clock, SystemClock
from core.config.settings import Settings
from core.database.engine import create_engine_for
from modules.dispatch import PoolRouter, RepublishDispatched
from modules.dispatch.dispatch_module import build_admit_runs, build_dispatch_runs
from modules.dispatch.services.admit_runs_service import AdmitRuns
from modules.dispatch.services.dispatch_runs_service import DispatchRuns
from modules.retry import ExponentialBackoff
from modules.runs import (
    CancelRun,
    ClaimRun,
    CompleteSegment,
    DecideApproval,
    HeartbeatRun,
    ReplayRun,
    RetryDueRuns,
    RunCreator,
    RunQueries,
    SubmitRun,
    Transitioner,
)
from modules.runs.runs_module import build_transitioner
from modules.schedules import FireSchedules
from modules.telemetry.services.build_metrics import build_metrics
from modules.telemetry.services.metrics_listener import MetricsListener
from modules.telemetry.services.trace_context import new_root_traceparent
from modules.workers import ReapDeadWorkers
from modules.workflows import load_pools


@dataclass(frozen=True)
class Platform:
    """The shared objects of a process: what the operations run on, and the operations."""

    settings: Settings
    clock: Clock
    engine: Engine
    uow_factory: Callable[[], PostgresUnitOfWork]
    client: RabbitClient
    producer: RabbitProducer
    transitioner: Transitioner
    creator: RunCreator
    submit: SubmitRun
    admit: AdmitRuns
    dispatch: DispatchRuns
    claim: ClaimRun
    heartbeat: HeartbeatRun
    complete: CompleteSegment
    decide: DecideApproval
    cancel: CancelRun
    replay: ReplayRun
    fire_schedules: FireSchedules
    retry_due: RetryDueRuns
    reap: ReapDeadWorkers
    republish: RepublishDispatched
    queries: RunQueries

    def close(self) -> None:
        """Close the broker connection and the database pool."""
        self.client.close()
        self.engine.dispose()


def build_platform(settings: Settings, clock: Clock | None = None) -> Platform:
    """Wire every operation on the settings' database and broker.

    The clock is the system's unless a test passes its own, so tests and processes are wired
    by the same code. The pools republishing watches are read from `pools.yaml` in the
    settings' workflows folder. A module below calls one above (`admit`, `dispatch`) through the
    callable it is handed here, and hears telemetry only through the listeners and the
    `new_traceparent` source handed in here. The metrics are built on the process's meter
    provider, which `setup_telemetry` sets when the process has an endpoint.
    """
    now = SystemClock() if clock is None else clock
    engine = create_engine_for(
        settings.database_url.get_secret_value(),
        statement_timeout_s=settings.db_statement_timeout_s,
        lock_timeout_s=settings.db_lock_timeout_s,
    )
    uow_factory = make_uow_factory(engine)
    client = RabbitClient(settings.rabbitmq_url.get_secret_value())
    producer = RabbitProducer(client)
    retry_policy = ExponentialBackoff(random.random)
    metrics_listener = MetricsListener(build_metrics())
    transitioner = build_transitioner(now, [metrics_listener])
    creator = RunCreator(now, [metrics_listener], new_root_traceparent)
    dispatch = build_dispatch_runs(uow_factory, transitioner, producer, PoolRouter(), now)
    admit = build_admit_runs(uow_factory, transitioner, dispatch.execute)
    complete = CompleteSegment(
        uow_factory,
        transitioner,
        retry_policy,
        now,
        settings.result_max_bytes,
        dispatch.execute,
        admit.execute,
    )
    pools = list(load_pools(settings.workflows_dir / "pools.yaml"))
    return Platform(
        settings=settings,
        clock=now,
        engine=engine,
        uow_factory=uow_factory,
        client=client,
        producer=producer,
        transitioner=transitioner,
        creator=creator,
        submit=SubmitRun(uow_factory, creator, admit.execute),
        admit=admit,
        dispatch=dispatch,
        claim=ClaimRun(uow_factory, transitioner, now),
        heartbeat=HeartbeatRun(uow_factory, now),
        complete=complete,
        decide=DecideApproval(uow_factory, transitioner, now, dispatch.execute),
        cancel=CancelRun(uow_factory, transitioner, now, admit.execute),
        replay=ReplayRun(uow_factory, transitioner, dispatch.execute),
        fire_schedules=FireSchedules(uow_factory, creator, now, admit.execute),
        retry_due=RetryDueRuns(uow_factory, transitioner, now, dispatch.execute),
        reap=ReapDeadWorkers(uow_factory, now, settings.heartbeat_timeout_s, complete),
        republish=RepublishDispatched(
            uow_factory, now, producer, PoolRouter(), pools, settings.republish_after_s
        ),
        queries=RunQueries(uow_factory),
    )
