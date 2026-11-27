"""Liveness and readiness (spec 17): the process is up; Postgres and RabbitMQ answer it."""

from collections.abc import Callable

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from apps.api.errors.not_ready_error import NotReady
from apps.platform import Platform
from core.broker import DEAD_QUEUE
from core.broker.errors.base_error import BrokerError
from core.errors.problem_schema import problem_responses
from core.logging import setup_logger

logger = setup_logger(__name__)


def example(status: str) -> dict[int | str, dict[str, object]]:
    """Document a health answer's example."""
    return {200: {"content": {"application/json": {"example": {"status": status}}}}}


def health_router(platform: Callable[[], Platform]) -> APIRouter:
    """Build `GET /healthz` and `GET /readyz`."""
    router = APIRouter(tags=["meta"])

    @router.get("/healthz", operation_id="healthz", responses=example("ok"))
    def healthz() -> dict[str, str]:
        """Say the process is up; it looks at nothing outside it."""
        return {"status": "ok"}

    @router.get(
        "/readyz", operation_id="readyz", responses=example("ready") | problem_responses(503)
    )
    def readyz() -> dict[str, str]:
        """Say the API can serve: Postgres runs `SELECT 1` and RabbitMQ reports a queue depth.

        The answer names only which service failed; what went wrong, with hosts and ports, goes
        to the log.
        """
        built = platform()
        try:
            with built.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except SQLAlchemyError as error:
            logger.warning("postgres_not_ready", exc_info=error)
            raise NotReady("postgres did not answer") from error
        try:
            built.producer.depth(DEAD_QUEUE)
        except BrokerError as error:
            logger.warning("rabbitmq_not_ready", exc_info=error)
            raise NotReady("rabbitmq did not answer") from error
        return {"status": "ready"}

    return router
