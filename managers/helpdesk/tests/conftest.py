"""Fixtures for the helpdesk tests: a clean environment, a fake helpdesk and the real external
service, each on loopback."""

import socket
import threading
import time
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from pydantic import TypeAdapter

from core.clock import SystemClock
from external.external_module import create_app, open_store
from managers.helpdesk.settings import chat_model, external_client, http_client
from managers.helpdesk.tests.support import Delivery, ExternalService, fake_helpdesk

ADDRESS = TypeAdapter(tuple[str, int])


def clear_caches() -> None:
    """Forget the chat model and the HTTP clients, closing each client that was built."""
    for client in (http_client, external_client):
        if client.cache_info().currsize:
            client().close()
        client.cache_clear()
    chat_model.cache_clear()


@pytest.fixture(autouse=True)
def helpdesk_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test in mock LLM mode, with no platform URLs, whatever the environment says."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    monkeypatch.setenv("LLM_MODE", "mock")
    monkeypatch.setenv("MOCK_LLM_DELAY_S", "0")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    clear_caches()
    yield
    clear_caches()


@contextmanager
def serving(app: FastAPI) -> Generator[str]:
    """Serve `app` in a thread on a free loopback port and give its URL."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{ADDRESS.validate_python(listener.getsockname())[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "the server never started"
            time.sleep(0.01)
        yield url
    finally:
        server.should_exit = True
        thread.join()
        listener.close()


@pytest.fixture
def helpdesk(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Delivery]]:
    """Serve the fake helpdesk, point `HELPDESK_URL` at it and give its deliveries."""
    app, stored = fake_helpdesk()
    with serving(app) as url:
        monkeypatch.setenv("HELPDESK_URL", url)
        clear_caches()
        yield stored


@pytest.fixture
def external(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ExternalService]:
    """Serve the real external app and point `EXTERNAL_URL` at it."""
    app = create_app(open_store(tmp_path / "external.sqlite3"), SystemClock(), time.sleep)
    with serving(app) as url:
        monkeypatch.setenv("EXTERNAL_URL", url)
        clear_caches()
        yield ExternalService(url)
