"""The one handler every error leaves the API through, as an RFC 9457 problem document."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import TypedDict

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import TypeAdapter
from starlette.exceptions import HTTPException
from starlette.routing import Match

from apps.api.errors.not_ready_error import NotReady
from core.errors import BaseError
from core.errors.problem_schema import PROBLEM_MEDIA_TYPE, Problem
from core.logging import setup_logger
from core.statemachine import InvalidTransition
from modules.runs import IdempotencyConflict, RunNotFound, RunState, available_actions
from modules.workflows import InvalidInput, UnknownVersion, UnknownWorkflow

logger = setup_logger(__name__)

# The errors a caller can cause, and the status each one is. Any other error is a bug of ours:
# a 500 that names nothing of what went wrong, which goes to the log instead.
STATUS_OF: tuple[tuple[type[BaseError], HTTPStatus], ...] = (
    (RunNotFound, HTTPStatus.NOT_FOUND),
    (UnknownWorkflow, HTTPStatus.NOT_FOUND),
    (UnknownVersion, HTTPStatus.NOT_FOUND),
    (InvalidTransition, HTTPStatus.CONFLICT),
    (IdempotencyConflict, HTTPStatus.UNPROCESSABLE_CONTENT),
    (InvalidInput, HTTPStatus.UNPROCESSABLE_CONTENT),
    (NotReady, HTTPStatus.SERVICE_UNAVAILABLE),
)
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
UNEXPECTED = "The server met an error it did not expect; it has been logged."


class _Issue(TypedDict):
    """The part of one pydantic validation error a caller needs: where, and what."""

    loc: list[str | int]
    msg: str


ISSUES = TypeAdapter(list[_Issue])


def install_problem_handlers(app: FastAPI) -> None:
    """Send every error the app can raise through `problem_for`.

    `Exception` is Starlette's last resort, which answers and then lets the error go on to the
    server's log; the other three are answered and end there.
    """

    def handle(request: Request, error: Exception) -> Response:
        """Answer `error` with its problem document."""
        return problem_for(app, request, error)

    for kind in (BaseError, RequestValidationError, HTTPException, Exception):
        app.add_exception_handler(kind, handle)


def problem_for(app: FastAPI, request: Request, error: Exception) -> Response:
    """Turn any error into its problem document."""
    if isinstance(error, HTTPException):
        headers = error.headers
        if error.status_code == HTTPStatus.METHOD_NOT_ALLOWED:
            headers = {"Allow": allowed_methods(app, request)}
        return problem(error.status_code, "about:blank", str(error.detail), headers)
    if isinstance(error, RequestValidationError):
        return problem(
            HTTPStatus.UNPROCESSABLE_CONTENT, "invalid_request", validation_detail(error)
        )
    if isinstance(error, InvalidTransition):
        return conflict(error)
    if isinstance(error, BaseError):
        status = status_of(error)
        if status is not None:
            return problem(status, error.type, error.message)
    logger.error("unexpected_error", path=request.url.path, exc_info=error)
    return problem(HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", UNEXPECTED)


def allowed_methods(app: FastAPI, request: Request) -> str:
    """Every method some route serves on the request's path.

    Starlette's 405 names only the methods of the first route that matched the path, and
    `/runs` has two routes, one for GET and one for POST. Each method is tried on the path.
    """
    allowed = [
        method
        for method in METHODS
        if any(
            route.matches({**request.scope, "method": method})[0] is Match.FULL
            for route in app.routes
        )
    ]
    return ", ".join(allowed)


def status_of(error: BaseError) -> HTTPStatus | None:
    """The status a caller's error is answered with; None for one no caller can cause."""
    return next((status for kind, status in STATUS_OF if isinstance(error, kind)), None)


def conflict(error: InvalidTransition) -> Response:
    """A 409 that says where the run is now and what may be done there.

    Only the run machine's events reach the API, so the state is one of the run's. The detail is
    built from the actions a caller knows, not from the machine's event names.
    """
    state = RunState(error.state)
    actions = [str(action) for action in available_actions(state)]
    allowed = (
        f"the actions allowed there are: {', '.join(actions)}"
        if actions
        else ("no action is allowed there")
    )
    return problem(
        HTTPStatus.CONFLICT,
        error.type,
        f"the run is {state}; {allowed}",
        state=state,
        allowed_actions=actions,
    )


def validation_detail(error: RequestValidationError) -> str:
    """Say where each problem in the request is and what it is, in one line."""
    raw: object = error.errors()
    return "; ".join(
        f"{'.'.join(str(part) for part in issue['loc'])}: {issue['msg']}"
        for issue in ISSUES.validate_python(raw)
    )


def problem(
    status: int,
    type: str,
    detail: str,
    headers: Mapping[str, str] | None = None,
    *,
    state: str | None = None,
    allowed_actions: list[str] | None = None,
) -> Response:
    """Build the problem document's response, leaving out the fields it has no value for."""
    body = Problem(
        type=type,
        title=HTTPStatus(status).phrase,
        status=status,
        detail=detail,
        state=state,
        allowed_actions=allowed_actions,
    )
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True),
        status_code=status,
        headers=headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )
