"""The state machine endpoint, the health checks and the API process itself."""

import dataclasses
import os
import signal
import subprocess
import sys
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from apps.api.app import create_app
from apps.platform import Platform
from core.database.engine import create_engine_for
from core.errors.problem_schema import Problem
from modules.runs import RUN_MACHINE
from tests.support.rabbit import RabbitManagement, vhost_of
from tests.support.serving import free_port, wait_until_healthy

JSON_OBJECT = TypeAdapter(dict[str, object])

STOP_S = 15.0
# Nothing listens on port 1, so a connection there is refused at once.
NOWHERE = "postgresql://nobody:nothing@127.0.0.1:1/nothing"


@pytest.mark.integration
def test_state_machines_returns_the_run_machine(api: TestClient) -> None:
    """The run machine as data, exactly as the code runs it."""
    assert api.get("/state-machines").json() == RUN_MACHINE.describe()


@pytest.mark.integration
def test_healthz_is_200_and_readyz_is_503_while_the_broker_is_down(
    api: TestClient,
    rabbit_url: str,
    rabbit_management: RabbitManagement,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Liveness never looks outside the process; readiness needs Postgres and RabbitMQ."""
    assert (api.get("/healthz").status_code, api.get("/readyz").status_code) == (200, 200)
    vhost = quote(vhost_of(rabbit_url), safe="")
    rabbit_management.request("DELETE", f"/vhosts/{vhost}")
    try:
        response = api.get("/readyz")
        assert api.get("/healthz").status_code == 200
    finally:
        rabbit_management.request("PUT", f"/vhosts/{vhost}")
    problem = Problem.model_validate_json(response.text)
    assert (response.status_code, problem.type) == (503, "not_ready")
    assert problem.detail == "rabbitmq did not answer"
    assert response.headers["content-type"] == "application/problem+json"
    logged = capsys.readouterr().out
    assert '"rabbitmq_not_ready"' in logged
    assert '"exc_type": "BrokerError"' in logged


@pytest.mark.integration
def test_readyz_is_503_while_postgres_is_down(
    platform: Platform, capsys: pytest.CaptureFixture[str]
) -> None:
    """A database that refuses connections makes the API not ready; the detail names no host."""
    unreachable = dataclasses.replace(platform, engine=create_engine_for(NOWHERE))
    with TestClient(create_app(unreachable)) as client:
        response = client.get("/readyz")
    problem = Problem.model_validate_json(response.text)
    assert (response.status_code, problem.detail) == (503, "postgres did not answer")
    assert "127.0.0.1" not in response.text
    assert '"postgres_not_ready"' in capsys.readouterr().out


def test_the_api_never_imports_workflow_code() -> None:
    """Importing the API's entry point loads no `managers` package (spec 6, point 17)."""
    probe = (
        "import sys, apps.api.main; "
        "sys.exit(any(m == 'managers' or m.startswith('managers.') for m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", probe], check=False, timeout=60)
    assert done.returncode == 0


@pytest.mark.integration
def test_the_api_process_serves_and_stops_on_sigterm(db_url: str, rabbit_url: str) -> None:
    """`python -m apps.api.main` serves the app and exits 0 when told to stop.

    Every line it writes is JSON, uvicorn's own access lines included.
    """
    port = free_port()
    # A developer's `.env` may name a collector; this API exports nowhere.
    env = os.environ | {
        "DATABASE_URL": db_url,
        "RABBITMQ_URL": rabbit_url,
        "OTEL_EXPORTER_OTLP_ENDPOINT": "",
    }
    command = [sys.executable, "-m", "apps.api.main", "--port", str(port)]
    process = subprocess.Popen(
        command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        wait_until_healthy(f"http://127.0.0.1:{port}/healthz")
    finally:
        process.send_signal(signal.SIGTERM)
        out, _ = process.communicate(timeout=STOP_S)
    assert process.returncode == 0
    lines = [JSON_OBJECT.validate_json(line) for line in out.splitlines()]
    assert any(line["logger"] == "uvicorn.access" for line in lines)
