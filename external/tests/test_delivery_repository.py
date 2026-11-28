import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from external import StoredDelivery
from external.external_module import open_store
from external.repositories.delivery_repository import DeliveryRepository

AT = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)

type Opener = Callable[[], DeliveryRepository]


@pytest.fixture
def opened(tmp_path: Path) -> Iterator[Opener]:
    """Open the store over one file, as often as a test asks, and close each one afterwards."""
    stores: list[DeliveryRepository] = []

    def open_one() -> DeliveryRepository:
        stores.append(open_store(tmp_path / "external.sqlite3"))
        return stores[-1]

    yield open_one
    for store in stores:
        store.close()


def test_a_new_key_is_stored_and_reported_as_created(opened: Opener) -> None:
    store = opened()
    delivery, created = store.save("r1:send", {"reply": "hi", "n": [1, None]}, AT)
    assert created
    assert (delivery.key, delivery.body, delivery.received_at) == (
        "r1:send",
        {"reply": "hi", "n": [1, None]},
        AT,
    )
    assert store.find("r1:send") == delivery
    assert store.all() == [delivery]


def test_a_non_utc_time_comes_back_with_its_offset(opened: Opener) -> None:
    at = datetime(2026, 11, 27, 17, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    opened().save("r1:send", {}, at)
    found = opened().find("r1:send")
    assert found is not None
    assert found.received_at == at
    assert found.received_at.utcoffset() == timedelta(hours=5, minutes=30)


def test_a_repeated_key_returns_the_first_delivery(opened: Opener) -> None:
    store = opened()
    first, _ = store.save("r1:send", {"n": 1}, AT)
    again, created = store.save("r1:send", {"n": 2}, AT + timedelta(seconds=1))
    assert (again, created) == (first, False)
    assert store.all() == [first]


def test_without_dedupe_a_repeated_key_is_stored_again(opened: Opener) -> None:
    store = opened()
    first, _ = store.save("r1:send", {"n": 1}, AT)
    second, created = store.save("r1:send", {"n": 2}, AT, dedupe=False)
    assert created
    assert second.id != first.id
    assert store.all() == [first, second]
    assert store.find("r1:send") == first


def test_an_unknown_key_is_not_found(opened: Opener) -> None:
    assert opened().find("nope") is None


def test_keys_survive_reopening_the_file(opened: Opener) -> None:
    first, _ = opened().save("r1:send", {}, AT)
    assert opened().save("r1:send", {}, AT) == (first, False)


def test_concurrent_saves_of_one_key_store_one_delivery(opened: Opener) -> None:
    store = opened()
    threads = 8
    barrier = threading.Barrier(threads)

    def save(_: int) -> tuple[StoredDelivery, bool]:
        barrier.wait()
        return store.save("r1:send", {}, AT)

    # Reading every result re-raises any error a thread hit, such as "database is locked".
    with ThreadPoolExecutor(threads) as pool:
        results = list(pool.map(save, range(threads)))

    assert len(store.all()) == 1
    assert sum(created for _, created in results) == 1
    assert len({delivery.id for delivery, _ in results}) == 1
