from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from core.types import TenantId
from modules.retry import RetrySettings
from modules.workflows import (
    GraphShape,
    NodeConcurrency,
    RegistrationError,
    Resources,
    RunConcurrency,
    ScheduleEntry,
    WorkflowFile,
    build_snapshot,
    load_workflow_file,
)
from modules.workflows.schemas.defaults_file import DefaultsFile
from modules.workflows.schemas.node_file import NodeFile
from modules.workflows.schemas.resources_file import ResourcesFile
from modules.workflows.tests.examples import DEFAULTS, POOLS, TRIAGE_SHAPE, example, write

type Change = Callable[[WorkflowFile, GraphShape], tuple[WorkflowFile, GraphShape]]


@pytest.fixture
def file(tmp_path: Path) -> WorkflowFile:
    return example(tmp_path)


def defaults_of(file: WorkflowFile) -> DefaultsFile:
    assert file.defaults is not None
    return file.defaults


def with_defaults(file: WorkflowFile, **update: object) -> WorkflowFile:
    """Return the file with some of its defaults changed."""
    return file.model_copy(update={"defaults": defaults_of(file).model_copy(update=update)})


def with_node(file: WorkflowFile, name: str, node: NodeFile) -> WorkflowFile:
    """Return the file with one node's entry replaced."""
    return file.model_copy(update={"nodes": {**file.nodes, name: node}})


def test_build_snapshot_resolves_defaults_and_overrides(file: WorkflowFile) -> None:
    snap = build_snapshot(file, TRIAGE_SHAPE, POOLS, DEFAULTS)
    assert snap.nodes["send"].retry == RetrySettings(5, 1.0, 2.0, 60.0)
    assert snap.nodes["draft"].retry == RetrySettings(3, 1.0, 2.0, 60.0)
    assert (snap.nodes["draft"].runs_on, snap.nodes["draft"].timeout_s) == ("1c0.5m", 120.0)
    assert snap.nodes["draft"].resources == Resources(250, 268435456)
    assert snap.nodes["draft"].concurrency is None
    assert snap.nodes["send"].concurrency == NodeConcurrency(4, 2, {TenantId("7f3c1e0a"): 3})
    assert snap.entry_nodes == ("classify",)
    assert sorted(snap.nodes) == ["approval", "classify", "draft", "send"]
    assert snap.concurrency == RunConcurrency(20, 5, {TenantId("7f3c1e0a"): 15})
    assert snap.schedules == (
        ScheduleEntry(
            "hourly-tenant-a",
            "0 * * * *",
            TenantId("7f3c1e0a"),
            {"ticket": {"subject": "...", "description": "..."}},
        ),
    )
    assert (snap.name, snap.version, snap.description) == ("ticket_triage", 1, file.description)
    assert snap.graph_hash == TRIAGE_SHAPE.graph_hash
    assert snap.input_schema == TRIAGE_SHAPE.input_schema


def test_platform_defaults_apply_when_the_file_gives_none(tmp_path: Path) -> None:
    bare = load_workflow_file(
        write(tmp_path, "name: bare\nversion: 1\ndefaults: {runs_on: 2c2m}\n")
    )
    snap = build_snapshot(bare, TRIAGE_SHAPE, POOLS, DEFAULTS)
    send = snap.nodes["send"]
    assert (send.runs_on, send.timeout_s, send.retry) == ("2c2m", 300.0, DEFAULTS.retry)
    assert (send.resources, send.concurrency, snap.concurrency, snap.schedules) == (
        None,
        None,
        None,
        (),
    )


def test_limits_left_out_of_a_concurrency_block_are_none(tmp_path: Path) -> None:
    text = "name: x\nversion: 1\nconcurrency: {max_runs: 2}\ndefaults: {runs_on: 1c0.5m}\n"
    text += "nodes: {send: {concurrency: {max: 1}}}\n"
    snap = build_snapshot(load_workflow_file(write(tmp_path, text)), TRIAGE_SHAPE, POOLS, DEFAULTS)
    assert snap.concurrency == RunConcurrency(2, None, {})
    assert snap.nodes["send"].concurrency == NodeConcurrency(1, None, {})


def test_the_content_hash_follows_the_settings(file: WorkflowFile) -> None:
    first = build_snapshot(file, TRIAGE_SHAPE, POOLS, DEFAULTS)
    assert build_snapshot(file, TRIAGE_SHAPE, POOLS, DEFAULTS).content_hash == first.content_hash
    changed = build_snapshot(with_defaults(file, timeout=60.0), TRIAGE_SHAPE, POOLS, DEFAULTS)
    assert changed.content_hash != first.content_hash


def node_not_in_graph(file: WorkflowFile, shape: GraphShape) -> tuple[WorkflowFile, GraphShape]:
    return with_node(file, "ghost", NodeFile()), shape


def pool_not_in_pools(file: WorkflowFile, shape: GraphShape) -> tuple[WorkflowFile, GraphShape]:
    return with_defaults(file, runs_on="8c32m"), shape


def no_runs_on_anywhere(file: WorkflowFile, shape: GraphShape) -> tuple[WorkflowFile, GraphShape]:
    return with_defaults(file, runs_on=None), shape


def resources_over_the_pool(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    big = NodeFile(resources=ResourcesFile.model_validate({"cpu": "250m", "memory": "1Gi"}))
    return with_node(file, "draft", big), shape


def two_schedules_one_name(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    return file.model_copy(update={"schedules": file.schedules * 2}), shape


def cron_of_six_fields_of_junk(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    (schedule,) = file.schedules
    junk = schedule.model_copy(update={"cron": "a b c d e f"})
    return file.model_copy(update={"schedules": (junk,)}), shape


def cron_with_seconds(file: WorkflowFile, shape: GraphShape) -> tuple[WorkflowFile, GraphShape]:
    (schedule,) = file.schedules
    seconds = schedule.model_copy(update={"cron": "* * * * * *"})
    return file.model_copy(update={"schedules": (seconds,)}), shape


def schedule_input_that_does_not_fit(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    (schedule,) = file.schedules
    wrong = schedule.model_copy(update={"input": {"ticket": "just text"}})
    return file.model_copy(update={"schedules": (wrong,)}), shape


def cron_that_never_fires(file: WorkflowFile, shape: GraphShape) -> tuple[WorkflowFile, GraphShape]:
    (schedule,) = file.schedules
    february_30 = schedule.model_copy(update={"cron": "0 0 30 2 *"})
    return file.model_copy(update={"schedules": (february_30,)}), shape


def entry_nodes_on_two_pools(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    return with_node(file, "draft", NodeFile(runs_on="2c2m")), replace(
        shape, entry_nodes=("classify", "draft")
    )


def limited_entry_node_with_company(
    file: WorkflowFile, shape: GraphShape
) -> tuple[WorkflowFile, GraphShape]:
    return file, replace(shape, entry_nodes=("classify", "send"))


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (node_not_in_graph, "unknown_node"),
        (pool_not_in_pools, "unknown_pool"),
        (no_runs_on_anywhere, "no_pool"),
        (resources_over_the_pool, "resources_exceed_pool"),
        (two_schedules_one_name, "duplicate_schedule"),
        (cron_of_six_fields_of_junk, "invalid_cron"),
        (cron_with_seconds, "invalid_cron"),
        (cron_that_never_fires, "invalid_cron"),
        (schedule_input_that_does_not_fit, "invalid_schedule_input"),
        (entry_nodes_on_two_pools, "step_spans_pools"),
        (limited_entry_node_with_company, "limited_node_not_alone"),
    ],
)
def test_registration_errors(file: WorkflowFile, change: Change, code: str) -> None:
    with pytest.raises(RegistrationError) as err:
        build_snapshot(*change(file, TRIAGE_SHAPE), POOLS, DEFAULTS)
    assert err.value.code == code
    assert code in str(err.value)


def test_a_step_rule_error_on_the_entry_nodes_names_its_code_once(file: WorkflowFile) -> None:
    with pytest.raises(RegistrationError) as err:
        build_snapshot(*entry_nodes_on_two_pools(file, TRIAGE_SHAPE), POOLS, DEFAULTS)
    assert err.value.detail.startswith("entry nodes: one step runs on several pools")
    assert err.value.message.count("step_spans_pools") == 1
    assert str(err.value) == err.value.message


def test_any_schedule_input_passes_when_the_graph_declares_no_input(file: WorkflowFile) -> None:
    (schedule,) = file.schedules
    loose = file.model_copy(
        update={"schedules": (schedule.model_copy(update={"input": {"anything": 1}}),)}
    )
    snap = build_snapshot(loose, replace(TRIAGE_SHAPE, input_schema=None), POOLS, DEFAULTS)
    assert (snap.input_schema, snap.schedules[0].input) == (None, {"anything": 1})


def test_a_schedule_input_that_does_not_fit_says_which_schedule_and_why(
    file: WorkflowFile,
) -> None:
    with pytest.raises(RegistrationError) as err:
        build_snapshot(*schedule_input_that_does_not_fit(file, TRIAGE_SHAPE), POOLS, DEFAULTS)
    assert err.value.detail == (
        "schedule 'hourly-tenant-a' has an input that does not fit: "
        'ticket: "just text" is not of type "object"'
    )
