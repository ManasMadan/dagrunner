"""Fixtures for the helpdesk tests: a clean environment and a fake helpdesk on loopback."""

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from pydantic import TypeAdapter

from managers.helpdesk.settings import chat_model, http_client
from managers.helpdesk.tests.support import Delivery, fake_helpdesk

ADDRESS = TypeAdapter(tuple[str, int])


def clear_caches() -> None:
    """Forget the chat model and the HTTP client, closing the client if one was built."""
    if http_client.cache_info().currsize:
        http_client().close()
    chat_model.cache_clear()
    http_client.cache_clear()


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


@pytest.fixture
def helpdesk(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Delivery]]:
    """Serve the fake helpdesk in a thread, point `HELPDESK_URL` at it and give its deliveries."""
    app, stored = fake_helpdesk()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{ADDRESS.validate_python(listener.getsockname())[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "the fake helpdesk never started"
            time.sleep(0.01)
        monkeypatch.setenv("HELPDESK_URL", url)
        clear_caches()
        yield stored
    finally:
        server.should_exit = True
        thread.join()
        listener.close()
