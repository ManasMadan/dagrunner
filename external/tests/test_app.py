import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from external.external_module import create_app, open_store

AT = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
JSON_OBJECT = TypeAdapter(dict[str, object])
JSON_OBJECTS = TypeAdapter(list[dict[str, object]])

type Answer = tuple[int, dict[str, object]]


class FixedClock:
    """A clock that always says the same time."""

    def now(self) -> datetime:
        """Return the fixed time."""
        return AT


class Client:
    """A test client over a fresh app, with the sleeps it was asked for."""

    def __init__(self, path: Path) -> None:
        """Build the app over the store at `path`, recording sleeps instead of sleeping."""
        self.sleeps: list[float] = []
        self.store = open_store(path)
        self.http = TestClient(create_app(self.store, FixedClock(), self.sleeps.append))

    def post(self, key: str | None, body: dict[str, object] | None = None) -> Answer:
        """Post a delivery with this idempotency key, or with none; return status and JSON."""
        headers = {} if key is None else {"Idempotency-Key": key}
        response = self.http.post("/deliveries", json=body or {"reply": "hi"}, headers=headers)
        return response.status_code, JSON_OBJECT.validate_json(response.content)

    def faults(self, **switches: object) -> Answer:
        """Set fault switches; return status and JSON."""
        response = self.http.post("/admin/faults", json=switches)
        return response.status_code, JSON_OBJECT.validate_json(response.content)

    def deliveries(self) -> list[dict[str, object]]:
        """List what the service has stored."""
        return JSON_OBJECTS.validate_json(self.http.get("/deliveries").content)


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Callable[[], Client]]:
    """Start the service over one file, as often as a test asks; each store closes afterwards."""
    clients: list[Client] = []

    def start_one() -> Client:
        clients.append(Client(tmp_path / "external.sqlite3"))
        return clients[-1]

    yield start_one
    for started in clients:
        started.store.close()


@pytest.fixture
def client(start: Callable[[], Client]) -> Client:
    return start()


def test_a_delivery_is_stored_and_answered_with_201(client: Client) -> None:
    code, answer = client.post("r1:send", {"reply": "hello"})
    assert code == 201
    assert (answer["key"], answer["received_at"]) == ("r1:send", "2026-11-27T12:00:00Z")
    assert client.deliveries() == [answer | {"body": {"reply": "hello"}}]


def test_a_repeated_key_gets_the_first_answer_and_is_stored_once(client: Client) -> None:
    (_, first), second = client.post("r1:send"), client.post("r1:send", {"reply": "other"})
    assert second == (200, first)
    assert len(client.deliveries()) == 1


def test_concurrent_posts_with_one_key_store_once(client: Client) -> None:
    barrier = threading.Barrier(4)

    def post(_: int) -> int:
        barrier.wait()
        return client.post("r1:send")[0]

    # Reading every result re-raises any error a thread hit.
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(post, range(4)))
    assert sorted(codes) == [200, 200, 200, 201]
    assert len(client.deliveries()) == 1


def test_with_dedupe_off_a_repeated_key_is_stored_twice(client: Client) -> None:
    assert client.faults(dedupe=False)[1]["dedupe"] is False
    (first_code, first), (second_code, second) = client.post("r1:send"), client.post("r1:send")
    assert (first_code, second_code) == (201, 201)
    assert first["delivery_id"] != second["delivery_id"]
    assert len(client.deliveries()) == 2


def test_fail_next_two_with_503_then_it_recovers(client: Client) -> None:
    client.faults(fail_next=2)
    codes = [client.post("r1:send")[0] for _ in range(3)]
    assert codes == [503, 503, 201]
    assert len(client.deliveries()) == 1


def test_fail_next_uses_the_status_given(client: Client) -> None:
    client.faults(fail_next=1, status=500)
    assert client.post("r1:send")[0] == 500


def test_delay_next_calls_the_injected_sleep(client: Client) -> None:
    client.faults(delay_next=2, delay_s=1.5)
    codes = [client.post(f"r{n}:send")[0] for n in range(3)]
    assert (codes, client.sleeps) == ([201, 201, 201], [1.5, 1.5])


def test_a_delayed_call_can_also_fail(client: Client) -> None:
    client.faults(delay_next=1, delay_s=2, fail_next=1)
    assert client.post("r1:send")[0] == 503
    assert client.sleeps == [2.0]


def test_faults_keep_the_switches_not_given(client: Client) -> None:
    client.faults(dedupe=False, status=502)
    assert client.faults(fail_next=1) == (
        200,
        {"fail_next": 1, "status": 502, "delay_next": 0, "delay_s": 0.0, "dedupe": False},
    )


@pytest.mark.parametrize(
    "switches",
    [{"fail_next": -1}, {"status": 200}, {"status": 600}, {"delay_s": -1}, {"oops": 1}],
)
def test_a_bad_fault_switch_is_422(client: Client, switches: dict[str, object]) -> None:
    assert client.faults(**switches)[0] == 422


def test_a_missing_or_empty_key_is_422(client: Client) -> None:
    assert client.post(None)[0] == 422
    assert client.post("")[0] == 422
    assert client.deliveries() == []


def test_healthz(client: Client) -> None:
    response = client.http.get("/healthz")
    assert (response.status_code, JSON_OBJECT.validate_json(response.content)) == (
        200,
        {"status": "ok"},
    )


def test_keys_survive_a_restart(start: Callable[[], Client]) -> None:
    _, first = start().post("r1:send")
    restarted = start()
    assert restarted.post("r1:send") == (200, first)
    assert len(restarted.deliveries()) == 1


def test_fault_switches_reset_on_a_restart(start: Callable[[], Client]) -> None:
    start().faults(fail_next=5, dedupe=False)
    restarted = start()
    assert restarted.post("r1:send")[0] == 201
    assert restarted.post("r1:send")[0] == 200
