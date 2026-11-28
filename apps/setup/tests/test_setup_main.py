"""The setup command on a real Postgres and RabbitMQ: migrate, register, declare."""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.postgres_unit_of_work import make_uow_factory
from apps.setup.main import broker_error, database_error, main
from core.config.settings import get_settings
from core.database.engine import create_engine_for
from modules.workflows import Schedule, WorkflowSnapshot
from tests.support.database import tables
from tests.support.rabbit import RabbitManagement, vhost_of

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / "workflows"
NEXT_VIDEO = WORKFLOWS / "next" / "video_transcode.yaml"
SETUP_TIMEOUT_S = 120.0


@pytest.fixture
def environment(
    monkeypatch: pytest.MonkeyPatch, empty_db_url: str, rabbit_url: str
) -> Iterator[dict[str, str]]:
    """Point the settings at an empty database, the test's vhost and the real workflows."""
    values = {
        "DATABASE_URL": empty_db_url,
        "RABBITMQ_URL": rabbit_url,
        "MANAGERS_PACKAGE": "managers",
        "WORKFLOWS_DIR": str(WORKFLOWS),
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    yield values
    get_settings.cache_clear()


def stored(db_url: str) -> tuple[list[WorkflowSnapshot], list[Schedule]]:
    """Every registered snapshot and every live schedule."""
    engine = create_engine_for(db_url)
    try:
        with make_uow_factory(engine)() as uow:
            snapshots = list(uow.workflows.all())
            schedules = [
                schedule
                for name in sorted({snapshot.name for snapshot in snapshots})
                for schedule in uow.schedules.for_workflow(name)
            ]
    finally:
        engine.dispose()
    return snapshots, schedules


def has_queue(management: RabbitManagement, rabbit_url: str, name: str) -> bool:
    """Whether the test's vhost has the queue."""
    try:
        management.queue(vhost_of(rabbit_url), name)
    except RuntimeError:
        return False
    return True


def test_setup_migrates_registers_and_declares(
    environment: dict[str, str], rabbit_management: RabbitManagement
) -> None:
    """From an empty database: our tables, LangGraph's, every workflow, and every queue."""
    assert main([]) == 0
    db_url = environment["DATABASE_URL"]
    assert {"runs", "checkpoints", "alembic_version"} <= tables(db_url)
    snapshots, schedules = stored(db_url)
    assert {(s.name, s.version) for s in snapshots} == {
        ("helpdesk", 1),
        ("ticket_triage", 1),
        ("video_transcode", 1),
    }
    assert [(s.workflow_name, s.name) for s in schedules] == [("video_transcode", "nightly")]
    for queue in ("runs.1c0.5m", "runs.2c2m", "runs.dead"):
        assert has_queue(rabbit_management, environment["RABBITMQ_URL"], queue)


def test_setup_run_twice_changes_nothing(environment: dict[str, str]) -> None:
    """A second run keeps every snapshot and every schedule's next fire time."""
    assert main([]) == 0
    first = stored(environment["DATABASE_URL"])
    assert main([]) == 0
    assert stored(environment["DATABASE_URL"]) == first


def test_also_loads_one_more_file(environment: dict[str, str]) -> None:
    """`--also` registers the next version of video_transcode, which becomes the latest."""
    assert main(["--also", str(NEXT_VIDEO)]) == 0
    snapshots, _ = stored(environment["DATABASE_URL"])
    assert [s.version for s in snapshots if s.name == "video_transcode"] == [1, 2]


def test_a_bad_workflow_file_fails_setup_with_the_reason(
    environment: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file with no graph behind it exits 1, logs its registration code and stores nothing."""
    bad = tmp_path / "ticket_triage.yaml"
    bad.write_text("name: ticket_triage\nversion: 9\ndefaults: {runs_on: 1c0.5m}\n")
    assert main(["--also", str(bad)]) == 1
    out = capsys.readouterr().out
    assert "setup_failed" in out
    assert "no_graph" in out
    assert stored(environment["DATABASE_URL"]) == ([], [])


def test_a_pool_named_dead_fails_setup_before_registering(
    environment: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A pool whose queue would be the dead-letter queue exits 1 as `invalid_file`."""
    (tmp_path / "pools.yaml").write_text("pools: {dead: {cpu: '1', memory: 1Gi}}\n")
    monkeypatch.setenv("WORKFLOWS_DIR", str(tmp_path))
    get_settings.cache_clear()
    assert main([]) == 1
    out = capsys.readouterr().out
    assert ("setup_failed" in out, "invalid_file" in out) == (True, True)
    assert stored(environment["DATABASE_URL"]) == ([], [])


def test_a_broker_that_cannot_be_reached_fails_setup_with_the_reason(
    environment: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broker that refuses every connection for the whole wait exits 1, before any step runs."""
    monkeypatch.setenv("RABBITMQ_URL", "amqp://guest:guest@127.0.0.1:1/%2F?connection_attempts=1")
    get_settings.cache_clear()
    assert main(["--wait-s", "0"]) == 1
    out = capsys.readouterr().out
    assert ("store_unreachable" in out, "rabbitmq did not accept a connection" in out) == (
        True,
        True,
    )
    assert "alembic_version" not in tables(environment["DATABASE_URL"])


def test_a_database_that_cannot_be_reached_fails_setup_with_the_reason(
    environment: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A Postgres that refuses every connection for the whole wait exits 1 and names it."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none?connect_timeout=1")
    get_settings.cache_clear()
    assert main(["--wait-s", "0"]) == 1
    assert "postgres did not accept a connection" in capsys.readouterr().out


def test_the_probes_say_nothing_when_the_stores_answer(
    environment: dict[str, str], db_url: str, rabbit_url: str
) -> None:
    """Both real stores accept a connection, so neither probe has a reason to report."""
    assert (database_error(db_url), broker_error(rabbit_url)) == (None, None)


def test_a_manager_that_does_not_import_fails_setup(
    environment: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken manager exits 1 before anything is registered, naming the module."""
    monkeypatch.setenv("MANAGERS_PACKAGE", "tests.support.managers")
    monkeypatch.setenv("WORKFLOWS_DIR", str(ROOT / "tests" / "support" / "workflows"))
    get_settings.cache_clear()
    assert main([]) == 1
    assert "tests.support.managers.broken.graph" in capsys.readouterr().out
    assert stored(environment["DATABASE_URL"]) == ([], [])


def test_it_runs_as_a_module(environment: dict[str, str]) -> None:
    """`python -m apps.setup.main` exits with the setup's code."""
    done = subprocess.run(
        [sys.executable, "-m", "apps.setup.main"],
        cwd=ROOT,
        env=os.environ | environment,
        check=False,
        timeout=SETUP_TIMEOUT_S,
    )
    assert done.returncode == 0
