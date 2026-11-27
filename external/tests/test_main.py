import http.client
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from pydantic import TypeAdapter

ADDRESS = TypeAdapter(tuple[str, int])
JSON_OBJECT = TypeAdapter(dict[str, object])


def free_port() -> int:
    """Ask the OS for a port nothing is listening on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return ADDRESS.validate_python(probe.getsockname())[1]


def get(port: int, path: str) -> dict[str, object]:
    """GET a path from localhost and return its JSON body."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.request("GET", path)
        return JSON_OBJECT.validate_json(connection.getresponse().read())
    finally:
        connection.close()


def test_python_m_external_serves_over_http(tmp_path: Path) -> None:
    port = free_port()
    env = os.environ | {
        "EXTERNAL_DB_PATH": str(tmp_path / "external.sqlite3"),
        "EXTERNAL_PORT": str(port),
        "EXTERNAL_HOST": "127.0.0.1",
    }
    child = subprocess.Popen([sys.executable, "-m", "external"], env=env)
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                assert get(port, "/healthz") == {"status": "ok"}
                break
            except ConnectionError:
                assert child.poll() is None, f"the service exited with {child.returncode}"
                assert time.monotonic() < deadline, "the service never answered /healthz"
                time.sleep(0.1)
        assert (tmp_path / "external.sqlite3").exists()
    finally:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
