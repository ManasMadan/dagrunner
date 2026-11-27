"""The problem document every HTTP error is sent as (RFC 9457), and how a route declares it."""

from http import HTTPStatus

from pydantic import BaseModel, ConfigDict

PROBLEM_MEDIA_TYPE = "application/problem+json"


class Problem(BaseModel):
    """One error, as RFC 9457 problem details.

    `type` is the error's short code (`run_not_found`), a relative URI reference, or
    `about:blank` for a plain HTTP error such as an unknown path. A 409 adds the run's current
    `state` and the `allowed_actions` there, so the caller knows what it may do instead.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "type": "invalid_transition",
                    "title": "Conflict",
                    "status": 409,
                    "detail": "run: event 'reject' is not permitted in state 'ready'",
                    "state": "ready",
                    "allowed_actions": ["cancel"],
                }
            ]
        }
    )

    type: str
    title: str
    status: int
    detail: str
    state: str | None = None
    allowed_actions: list[str] | None = None


def problem_responses(*statuses: int) -> dict[int | str, dict[str, object]]:
    """Declare that a route answers each of `statuses` with a problem document.

    The schema is given inline under `application/problem+json`. Passing it as a `model`
    instead would make FastAPI document it under `application/json`, which is never sent.
    """
    schema = Problem.model_json_schema()
    return {
        status: {
            "description": HTTPStatus(status).phrase,
            "content": {PROBLEM_MEDIA_TYPE: {"schema": schema}},
        }
        for status in statuses
    }
