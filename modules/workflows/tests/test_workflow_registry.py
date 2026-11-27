import uuid

import pytest

from modules.workflows import (
    WorkflowAlreadyRegistered,
    WorkflowVersionNotAvailable,
    discover_workflows,
    get_builder,
    workflow,
)


def unique_name() -> str:
    """Return a workflow name no other test registers, since the registry lives for the process."""
    return f"test-{uuid.uuid4()}"


def build() -> object:
    """Stand in for a function that builds a graph."""
    return "a graph"


def test_decorator_registers_and_a_missing_version_raises() -> None:
    name = unique_name()
    assert workflow(name, version=1)(build) is build
    assert get_builder(name, 1) is build
    with pytest.raises(WorkflowVersionNotAvailable) as err:
        get_builder(name, 2)
    assert (err.value.name, err.value.version) == (name, 2)


def test_registering_one_name_and_version_twice_fails() -> None:
    name = unique_name()
    workflow(name, version=1)(build)
    with pytest.raises(WorkflowAlreadyRegistered, match=name):
        workflow(name, version=1)(build)


def test_discover_imports_every_manager_and_reports_a_broken_one() -> None:
    errors = discover_workflows("tests.support.managers")
    assert [e.module for e in errors] == ["tests.support.managers.broken.graph"]
    assert "RuntimeError" in errors[0].message
    assert get_builder("linear", 1) is not None
    assert discover_workflows("tests.support.managers") == errors  # a second pass is harmless
