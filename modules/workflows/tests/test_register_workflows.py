"""Registering settings files against their graphs, against a real Postgres."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import TenantId
from modules.graph.services.shape_of import shape_of
from modules.workflows import (
    GraphShape,
    RegistrationError,
    Schedule,
    discover_workflows,
    get_builder,
)
from modules.workflows.services.register_workflows_service import RegisterWorkflows
from tests.support.fakes import FakeClock
from tests.support.registration import DEFAULTS, POOLS, WORKFLOWS, register_samples, sample_files

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

LINEAR = WORKFLOWS / "linear.yaml"
VERSIONED = WORKFLOWS / "versioned.yaml"
# Version 2 keeps `nightly` as it was, moves `hourly` to half past and drops `weekly`.
VERSIONED_2 = WORKFLOWS / "next" / "versioned.yaml"


@pytest.fixture(autouse=True)
def samples() -> None:
    """Import the sample graphs, so their builders are registered."""
    discover_workflows("tests.support.managers")


def registrar(
    uow_factory: Factory,
    clock: FakeClock,
    shape: Callable[[object], GraphShape] = shape_of,
) -> RegisterWorkflows:
    """Build the operation over the sample pools, with the real registry."""
    return RegisterWorkflows(uow_factory, POOLS, DEFAULTS, clock, get_builder, shape)


def write(folder: Path, text: str, name: str = "workflow.yaml") -> Path:
    """Write a settings file and return its path."""
    path = folder / name
    path.write_text(text)
    return path


def schedules(uow_factory: Factory, name: str = "versioned") -> list[Schedule]:
    """Read a workflow's live schedule entries."""
    with uow_factory() as uow:
        return list(uow.schedules.for_workflow(name))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """A time in November 2026, UTC."""
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def test_register_stores_a_snapshot_and_its_schedules(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """Registering stores the snapshot and makes its schedules live, each due at its next tick."""
    (snapshot,) = registrar(uow_factory, clock).execute([VERSIONED])
    with uow_factory() as uow:
        assert uow.workflows.get("versioned", 1) == snapshot
    assert (snapshot.entry_nodes, snapshot.nodes["b"].runs_on) == (("a",), "1c0.5m")
    assert schedules(uow_factory) == [
        Schedule("versioned", "hourly", "0 * * * *", TenantId("a"), {"ran": []}, at(27, 10)),
        Schedule("versioned", "nightly", "0 2 * * *", TenantId("a"), {"ran": []}, at(28, 2)),
        Schedule("versioned", "weekly", "0 3 * * 1", TenantId("b"), {"ran": []}, at(30, 3)),
    ]


def test_registering_the_same_content_again_changes_nothing(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """Registering the same files again is a no-op, even later on."""
    first = registrar(uow_factory, clock).execute([VERSIONED, LINEAR])
    before = schedules(uow_factory)
    clock.advance(3 * 86400)
    assert registrar(uow_factory, clock).execute([VERSIONED, LINEAR]) == first
    with uow_factory() as uow:
        assert list(uow.workflows.all()) == sorted(first, key=lambda s: s.name)
    assert schedules(uow_factory) == before


type Change = tuple[Path, Callable[[object], GraphShape]]


def grown(graph: object) -> GraphShape:
    """Read a graph's shape with one more edge, as if its code changed under the same version."""
    shape = shape_of(graph)
    return replace(shape, edges=(*shape.edges, ("a", "c", False)))


def settings_changed(tmp_path: Path) -> Change:
    """The same version with another description, over the same graph."""
    text = LINEAR.read_text().replace("Run a, b and c", "Run three nodes")
    return write(tmp_path, text), shape_of


def graph_edge_added(tmp_path: Path) -> Change:
    """The same file over a graph with one more edge."""
    return LINEAR, grown


@pytest.mark.parametrize("change", [settings_changed, graph_edge_added])
def test_a_change_without_a_version_bump_fails(
    uow_factory: Factory,
    clock: FakeClock,
    tmp_path: Path,
    change: Callable[[Path], Change],
) -> None:
    """Changed settings or a changed graph under the same version is refused."""
    registrar(uow_factory, clock).execute([LINEAR])
    path, shape = change(tmp_path)
    with pytest.raises(RegistrationError) as error:
        registrar(uow_factory, clock, shape).execute([path])
    assert error.value.code == "changed_without_version_bump"
    assert "linear" in error.value.detail


def test_a_file_with_no_graph_for_its_version_fails(
    uow_factory: Factory, clock: FakeClock, tmp_path: Path
) -> None:
    """A file with no graph for its version is refused, and nothing in the batch is stored."""
    path = write(tmp_path, LINEAR.read_text().replace("version: 1", "version: 9"))
    with pytest.raises(RegistrationError) as error:
        registrar(uow_factory, clock).execute([LINEAR, path])
    assert (error.value.code, str(path) in error.value.detail) == ("no_graph", True)
    with uow_factory() as uow:
        assert list(uow.workflows.all()) == []  # one transaction: the good file is not kept


def _raises() -> object:
    """A builder whose manager code fails."""
    message = "the manager's builder failed"
    raise RuntimeError(message)


@pytest.mark.parametrize(
    ("builder", "said"), [(_raises, "builder failed"), (lambda: "a string", "StateGraph")]
)
def test_a_builder_that_raises_or_returns_no_graph_fails(
    uow_factory: Factory, clock: FakeClock, builder: Callable[[], object], said: str
) -> None:
    """Whatever the builder does wrong is `not_a_graph`, naming the file, and nothing is stored."""
    register = RegisterWorkflows(
        uow_factory, POOLS, DEFAULTS, clock, lambda _name, _version: builder, shape_of
    )
    with pytest.raises(RegistrationError) as error:
        register.execute([LINEAR])
    assert (error.value.code, str(LINEAR) in error.value.detail) == ("not_a_graph", True)
    assert said in error.value.detail
    with uow_factory() as uow:
        assert list(uow.workflows.all()) == []


def test_a_new_version_replaces_the_schedules_and_keeps_the_old_snapshot(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """The latest version's schedules are the live ones, and older snapshots stay."""
    (v1,) = registrar(uow_factory, clock).execute([VERSIONED])
    (v2,) = registrar(uow_factory, clock).execute([VERSIONED_2])
    with uow_factory() as uow:
        assert (uow.workflows.get("versioned", 1), uow.workflows.latest("versioned")) == (v1, v2)
    assert [(s.name, s.input) for s in schedules(uow_factory)] == [
        ("hourly", {"ran": []}),
        ("nightly", {"ran": [], "v": 2}),
    ]
    # Loading the old version again afterwards does not bring its schedules back.
    registrar(uow_factory, clock).execute([VERSIONED])
    assert [s.name for s in schedules(uow_factory)] == ["hourly", "nightly"]


def test_next_fire_at_survives_when_the_cron_text_is_unchanged(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """An entry whose cron text is unchanged keeps its next fire time across versions."""
    registrar(uow_factory, clock).execute([VERSIONED])
    clock.advance(86400)  # 2026-11-28 09:00
    registrar(uow_factory, clock).execute([VERSIONED_2])
    assert [(s.name, s.next_fire_at) for s in schedules(uow_factory)] == [
        ("hourly", at(28, 9, 30)),  # the cron changed, so it is worked out again from now
        ("nightly", at(28, 2)),  # unchanged, so a tick that is due is not skipped
    ]


def test_the_samples_all_register(uow_factory: Factory) -> None:
    """Every sample settings file registers against its sample graph."""
    register_samples(uow_factory)
    with uow_factory() as uow:
        assert [s.name for s in uow.workflows.all()] == sorted(p.stem for p in sample_files())
