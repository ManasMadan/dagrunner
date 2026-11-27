"""Finding a free port and waiting for a server a test started to answer on loopback."""

import socketserver
import time

import httpx

STARTUP_S = 30.0
POLL_S = 0.2


def free_port() -> int:
    """A loopback port nothing listens on right now."""
    with socketserver.TCPServer(("127.0.0.1", 0), socketserver.BaseRequestHandler) as probe:
        return probe.server_address[1]


def wait_until_healthy(url: str) -> None:
    """Poll `url` until it answers 200, failing after `STARTUP_S`."""
    deadline = time.monotonic() + STARTUP_S
    while time.monotonic() < deadline:
        try:
            if httpx.get(url).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(POLL_S)
    raise AssertionError(f"{url} did not answer within {STARTUP_S} s")
