import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from tests.support.serving import free_port


def test_python_m_helpdesk_serves_over_http(tmp_path: Path) -> None:
    """`python -m helpdesk` reads its settings, creates its file and answers /healthz."""
    port = free_port()
    env = os.environ | {
        "HELPDESK_DB_PATH": str(tmp_path / "helpdesk.sqlite3"),
        "HELPDESK_PORT": str(port),
        "HELPDESK_HOST": "127.0.0.1",
        "DAGRUNNER_API_URL": "http://127.0.0.1:1",
    }
    child = subprocess.Popen([sys.executable, "-m", "helpdesk"], env=env)
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                assert httpx.get(f"http://127.0.0.1:{port}/healthz").json() == {"status": "ok"}
                break
            except httpx.TransportError:
                assert child.poll() is None, f"the helpdesk exited with {child.returncode}"
                assert time.monotonic() < deadline, "the helpdesk never answered /healthz"
                time.sleep(0.1)
        assert (tmp_path / "helpdesk.sqlite3").exists()
    finally:
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
