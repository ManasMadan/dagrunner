"""Fixtures for the ticket_triage tests: a clean environment and the external service."""

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from pydantic import TypeAdapter

from core.clock import SystemClock
from external.external_module import create_app, open_store
from managers.ticket_triage.settings import chat_model, http_client
from managers.ticket_triage.tests.support import ExternalService

ADDRESS = TypeAdapter(tuple[str, int])


def clear_caches() -> None:
    """Forget the chat model and the HTTP client, closing the client if one was built."""
    if http_client.cache_info().currsize:
        http_client().close()
    chat_model.cache_clear()
    http_client.cache_clear()


@pytest.fixture(autouse=True)
def triage_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test in mock LLM mode, whatever the developer's own environment says.

    The platform's URLs are removed, so every test shows the manager runs without them.
    """
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    monkeypatch.setenv("LLM_MODE", "mock")
    monkeypatch.setenv("MOCK_LLM_DELAY_S", "0")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    clear_caches()
    yield
    clear_caches()


@pytest.fixture
def external(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ExternalService]:
    """Serve the real external app in a thread and point `EXTERNAL_URL` at it."""
    app = create_app(open_store(tmp_path / "external.sqlite3"), SystemClock(), time.sleep)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{ADDRESS.validate_python(listener.getsockname())[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "the external service never started"
            time.sleep(0.01)
        monkeypatch.setenv("EXTERNAL_URL", url)
        clear_caches()
        yield ExternalService(url)
    finally:
        server.should_exit = True
        thread.join()
        listener.close()
