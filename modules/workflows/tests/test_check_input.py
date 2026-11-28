from dataclasses import replace

import pytest

from core.types import JsonObject
from modules.workflows import InvalidInput, check_input
from modules.workflows.services.check_input import MAX_PROBLEMS, input_problems
from modules.workflows.tests.examples import TICKET_INPUT
from tests.support.builders import SNAPSHOT

TICKETED = replace(SNAPSHOT, input_schema=TICKET_INPUT)
TICKET: JsonObject = {"ticket": {"subject": "Refund", "description": "Charged twice"}}


def test_an_input_that_fits_passes() -> None:
    check_input(TICKETED, TICKET)


def test_a_version_without_an_input_schema_takes_any_object() -> None:
    check_input(replace(SNAPSHOT, input_schema=None), {"anything": [1, "two"]})


def test_an_input_that_does_not_fit_says_where_and_what() -> None:
    with pytest.raises(InvalidInput) as err:
        check_input(TICKETED, {"ticket": {"subject": 7}})
    assert (err.value.name, err.value.version, err.value.type) == ("wf", 1, "invalid_input")
    assert err.value.problems == (
        'ticket: "description" is a required property; ticket.subject: 7 is not of type "string"'
    )
    assert (
        err.value.message == f"the input does not fit workflow 'wf' version 1: {err.value.problems}"
    )


def test_a_problem_at_the_top_is_said_to_be_in_the_input() -> None:
    assert input_problems(TICKET_INPUT, {}) == ['input: "ticket" is a required property']


def test_at_most_a_few_problems_are_named() -> None:
    schema: JsonObject = {"type": "object", "additionalProperties": {"type": "string"}}
    many: JsonObject = {f"k{i}": i for i in range(MAX_PROBLEMS + 3)}
    assert len(input_problems(schema, many)) == MAX_PROBLEMS
