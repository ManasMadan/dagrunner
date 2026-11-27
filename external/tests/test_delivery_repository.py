import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from external import StoredDelivery
from external.external_module import open_store

AT = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def test_a_new_key_is_stored_and_reported_as_created(tmp_path: Path) -> None:
    store = open_store(tmp_path / "external.sqlite3")
    delivery, created = store.save("r1:send", {"reply": "hi", "n": [1, None]}, AT)
    assert created
    assert (delivery.key, delivery.body, delivery.received_at) == (
        "r1:send",
        {"reply": "hi", "n": [1, None]},
        AT,
    )
    assert store.find("r1:send") == delivery
    assert store.all() == [delivery]


def test_a_repeated_key_returns_the_first_delivery(tmp_path: Path) -> None:
    store = open_store(tmp_path / "external.sqlite3")
    first, _ = store.save("r1:send", {"n": 1}, AT)
    again, created = store.save("r1:send", {"n": 2}, AT + timedelta(seconds=1))
    assert (again, created) == (first, False)
    assert store.all() == [first]


def test_without_dedupe_a_repeated_key_is_stored_again(tmp_path: Path) -> None:
    store = open_store(tmp_path / "external.sqlite3")
    first, _ = store.save("r1:send", {"n": 1}, AT)
    second, created = store.save("r1:send", {"n": 2}, AT, dedupe=False)
    assert created
    assert second.id != first.id
    assert store.all() == [first, second]
    assert store.find("r1:send") == first


def test_an_unknown_key_is_not_found(tmp_path: Path) -> None:
    assert open_store(tmp_path / "external.sqlite3").find("nope") is None


def test_keys_survive_reopening_the_file(tmp_path: Path) -> None:
    path = tmp_path / "external.sqlite3"
    first, _ = open_store(path).save("r1:send", {}, AT)
    assert open_store(path).save("r1:send", {}, AT) == (first, False)


def test_concurrent_saves_of_one_key_store_one_delivery(tmp_path: Path) -> None:
    store = open_store(tmp_path / "external.sqlite3")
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
