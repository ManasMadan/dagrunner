"""Check a run's input against the input schema of the workflow version it runs on."""

import jsonschema_rs

from core.types import JsonObject, JsonValue
from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.errors.invalid_input_error import InvalidInput

# Enough to fix a request in one go without a wall of text for a badly wrong one.
MAX_PROBLEMS = 5


def check_input(snapshot: WorkflowSnapshot, value: JsonObject) -> None:
    """Raise `InvalidInput` when `value` breaks the version's input schema.

    A version without an input schema takes any JSON object, as every version did before
    graphs declared their input.
    """
    if snapshot.input_schema is None:
        return
    problems = input_problems(snapshot.input_schema, value)
    if problems:
        raise InvalidInput(snapshot.name, snapshot.version, "; ".join(problems))


def input_problems(schema: JsonObject, value: JsonValue) -> list[str]:
    """Each way `value` breaks `schema`, as `where: what`, at most `MAX_PROBLEMS` of them."""
    errors = jsonschema_rs.validator_for(schema).iter_errors(value)
    problems: list[str] = []
    for error in errors:
        where = ".".join(str(part) for part in error.instance_path) or "input"
        problems.append(f"{where}: {error.message}")
        if len(problems) == MAX_PROBLEMS:
            break
    return problems
