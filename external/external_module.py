"""Builds the simulated external service: its store over one SQLite file, and its app."""

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import URL, Connection, create_engine, event
from sqlalchemy.orm import sessionmaker

from core.clock import Clock
from external.models.external_base_model import ExternalBase
from external.protocols.deliveries_protocol import Deliveries
from external.repositories.delivery_repository import DeliveryRepository
from external.routers.deliveries_router import deliveries_router
from external.routers.faults_router import faults_router
from external.services.fault_board import FaultBoard
from external.services.receive_delivery_service import ReceiveDelivery


def _begin_immediate(connection: Connection) -> None:
    """Begin each transaction by taking SQLite's write lock, before anything is read."""
    connection.exec_driver_sql("BEGIN IMMEDIATE")


def open_store(path: Path) -> DeliveryRepository:
    """Open the SQLite file at `path`, creating it and its table if they are not there yet.

    sqlite3 on its own begins a transaction only at the first write, so a save would look its
    key up before it held any lock, and two saves of one key could both insert. Turning the
    driver's own BEGIN off and issuing `BEGIN IMMEDIATE` from the engine's begin event makes the
    lookup and the insert one locked step; SQLAlchemy's documented recipe for SQLite
    transactions. The 30 s busy timeout lets a waiting writer queue rather than fail.
    """
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"isolation_level": None, "timeout": 30},
    )
    event.listen(engine, "begin", _begin_immediate)
    ExternalBase.metadata.create_all(engine)
    return DeliveryRepository(sessionmaker(engine))


def create_app(store: Deliveries, clock: Clock, sleep: Callable[[float], None]) -> FastAPI:
    """Build the app over a store, with the clock and sleep passed in so tests control time."""
    app = FastAPI(title="dagrunner external service")
    board = FaultBoard()
    app.include_router(deliveries_router(ReceiveDelivery(store, board, clock, sleep), store))
    app.include_router(faults_router(board))

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Say the service is up."""
        return {"status": "ok"}

    return app
