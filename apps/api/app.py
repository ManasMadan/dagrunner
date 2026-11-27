"""The API app: each module's routes, the health routes and the problem handler (spec 17)."""

from collections.abc import Callable

from fastapi import FastAPI

from apps.api.errors.platform_not_attached_error import PlatformNotAttached
from apps.api.health_router import health_router
from apps.api.problem_handlers import install_problem_handlers
from apps.platform import Platform
from modules.runs.routers.approvals_router import approvals_router
from modules.runs.routers.dead_letters_router import dead_letters_router
from modules.runs.routers.runs_router import runs_router
from modules.runs.routers.state_machines_router import state_machines_router
from modules.telemetry.services.trace_context import current_traceparent
from modules.workflows.routers.workflows_router import workflows_router

DESCRIPTION = """\
dagrunner runs agentic workflows, written as LangGraph graphs, durably on worker pools.
Every error is an RFC 9457 problem document (`application/problem+json`).
"""


def build_app(platform: Callable[[], Platform]) -> FastAPI:
    """Assemble the app. Each route reaches the platform through `platform` when it is called.

    That lets the OpenAPI document be built from an app with no database or broker behind it.
    """
    app = FastAPI(title="dagrunner", version="0.1.0", description=DESCRIPTION)
    install_problem_handlers(app)
    app.include_router(
        runs_router(
            lambda: platform().submit,
            lambda: platform().cancel,
            lambda: platform().replay,
            lambda: platform().queries,
            current_traceparent,
        )
    )
    app.include_router(approvals_router(lambda: platform().decide))
    app.include_router(dead_letters_router(lambda: platform().queries))
    app.include_router(workflows_router(lambda: platform().queries))
    app.include_router(state_machines_router())
    app.include_router(health_router(platform))
    return app


def create_app(platform: Platform) -> FastAPI:
    """The app serving `platform`."""
    return build_app(lambda: platform)


def document_app() -> FastAPI:
    """The app as it describes itself, for `make openapi`; every operation on it fails."""
    return build_app(no_platform)


def no_platform() -> Platform:
    """Refuse to serve: the app was built only to describe itself."""
    raise PlatformNotAttached
