"""Deliveries the service has received, kept in its own SQLite file."""

import json
import uuid
from datetime import datetime

from pydantic import TypeAdapter
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from external.dto.stored_delivery_dto import JsonObject, StoredDelivery
from external.models.delivery_model import DeliveryModel

_BODY = TypeAdapter[JsonObject](JsonObject)


class DeliveryRepository:
    """Deliveries in one SQLite file, which outlives the process so seen keys survive restarts.

    Each call opens its own session, because the web server calls in from several threads. The
    engine begins every transaction with `BEGIN IMMEDIATE` (see
    `external_module.open_store`), and SQLite's file lock is what keeps two writers apart.
    """

    def __init__(self, engine: Engine) -> None:
        """Keep the engine, and a session factory on it."""
        self._engine = engine
        self._sessions = sessionmaker(engine)

    def close(self) -> None:
        """Close the engine's pooled connections to the file."""
        self._engine.dispose()

    def save(
        self, key: str, body: JsonObject, at: datetime, *, dedupe: bool = True
    ) -> tuple[StoredDelivery, bool]:
        """Store a delivery and return it with True, or return the first one with this key.

        With `dedupe` on, a key seen before is not stored again: the first delivery comes back
        with False. The transaction holds SQLite's write lock from its start, so two calls with
        the same key cannot both find nothing and both insert. With `dedupe` off every repeat is
        stored, which is the point of turning it off.
        """
        with self._sessions.begin() as session:
            first = _first(session, key) if dedupe else None
            if first is not None:
                return first, False
            row = DeliveryModel(
                id=str(uuid.uuid7()), key=key, body=json.dumps(body), received_at=at.isoformat()
            )
            session.add(row)
            return _delivery(row), True

    def find(self, key: str) -> StoredDelivery | None:
        """Return the first delivery with this key, or None if the key is new."""
        with self._sessions() as session:
            return _first(session, key)

    def all(self) -> list[StoredDelivery]:
        """Return every delivery in the order it arrived."""
        with self._sessions() as session:
            rows = session.scalars(select(DeliveryModel).order_by(DeliveryModel.seq))
            return [_delivery(row) for row in rows]


def _first(session: Session, key: str) -> StoredDelivery | None:
    """Return the earliest delivery with this key, in the session's transaction."""
    row = session.scalars(
        select(DeliveryModel).where(DeliveryModel.key == key).order_by(DeliveryModel.seq).limit(1)
    ).first()
    return None if row is None else _delivery(row)


def _delivery(row: DeliveryModel) -> StoredDelivery:
    """Turn a row into a delivery, parsing the body back into JSON."""
    return StoredDelivery(
        row.id, row.key, _BODY.validate_json(row.body), datetime.fromisoformat(row.received_at)
    )
