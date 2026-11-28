"""Builds the helpdesk: its store over one SQLite file, and its app."""

from html import escape
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import URL, Connection, create_engine, event

from core.clock import Clock
from core.statemachine import InvalidTransition
from helpdesk.errors.draft_unchanged_error import DraftUnchanged
from helpdesk.errors.no_action_proposed_error import NoActionProposed
from helpdesk.errors.no_run_error import NoRun
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.errors.ticket_changed_error import TicketChanged
from helpdesk.errors.ticket_finished_error import TicketFinished
from helpdesk.errors.ticket_not_found_error import TicketNotFound
from helpdesk.models.helpdesk_base_model import HelpdeskBase
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.routers.admin_router import admin_router
from helpdesk.routers.customer_router import customer_router
from helpdesk.routers.deliveries_router import deliveries_router
from helpdesk.routers.tickets_api_router import tickets_api_router
from helpdesk.services.decide_ticket_service import DecideTicket
from helpdesk.services.retry_ticket_service import RetryTicket
from helpdesk.services.submit_ticket_service import SubmitTicket
from helpdesk.services.sync_ticket_service import SyncTicket

TEMPLATES = Path(__file__).parent / "templates"
# The status each error answers with; its message is the body.
ERROR_STATUS: dict[type[Exception], int] = {
    TicketNotFound: status.HTTP_404_NOT_FOUND,
    InvalidTransition: status.HTTP_409_CONFLICT,
    NoRun: status.HTTP_409_CONFLICT,
    TicketFinished: status.HTTP_409_CONFLICT,
    NoActionProposed: status.HTTP_422_UNPROCESSABLE_CONTENT,
    DraftUnchanged: status.HTTP_422_UNPROCESSABLE_CONTENT,
    PlatformUnavailable: status.HTTP_503_SERVICE_UNAVAILABLE,
}


def _begin_immediate(connection: Connection) -> None:
    """Begin each transaction by taking SQLite's write lock, before anything is read."""
    connection.exec_driver_sql("BEGIN IMMEDIATE")


def open_store(path: Path) -> TicketRepository:
    """Open the SQLite file at `path`, creating it and its tables if they are not there yet.

    As in `external`, sqlite3's own BEGIN is turned off and the engine issues `BEGIN IMMEDIATE`,
    so a lookup and the write that depends on it are one locked step; the 30 s busy timeout
    lets a waiting writer queue rather than fail.
    """
    engine = create_engine(
        URL.create("sqlite", database=str(path)),
        connect_args={"isolation_level": None, "timeout": 30},
    )
    event.listen(engine, "begin", _begin_immediate)
    HelpdeskBase.metadata.create_all(engine)
    return TicketRepository(engine)


def _templates() -> Jinja2Templates:
    """The page templates, with autoescaping on, since every page shows what customers typed."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(), auto_reload=False
    )
    return Jinja2Templates(env=env)


def _answer_error(_: Request, error: Exception) -> PlainTextResponse:
    """Answer one of the helpdesk's errors with its status and message."""
    return PlainTextResponse(str(error), ERROR_STATUS[type(error)])


def _answer_changed(request: Request, error: Exception) -> HTMLResponse:
    """Answer a click on an out-of-date page with 409, and send the browser back to the
    ticket's page (the decision's path without its last part), where the next read shows the
    latest proposal."""
    url = escape(request.url.path.rsplit("/", 1)[0])
    body = f'<meta http-equiv="refresh" content="1; url={url}"><p>{escape(str(error))}.</p>'
    return HTMLResponse(body, status.HTTP_409_CONFLICT)


def create_app(store: Tickets, platform: Platform, clock: Clock) -> FastAPI:
    """Build the app over a store and a platform client, with the clock passed in."""
    app = FastAPI(title="dagrunner helpdesk")
    templates = _templates()
    sync = SyncTicket(store, platform, clock)
    submit = SubmitTicket(store, platform, clock)
    decide = DecideTicket(store, platform)
    retry = RetryTicket(store, platform, clock)
    app.include_router(customer_router(store, submit, sync, clock, templates))
    app.include_router(admin_router(store, sync, decide, retry, clock, templates))
    app.include_router(deliveries_router(store, clock))
    app.include_router(tickets_api_router(store, sync))
    for error in ERROR_STATUS:
        app.add_exception_handler(error, _answer_error)
    app.add_exception_handler(TicketChanged, _answer_changed)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Say the service is up."""
        return {"status": "ok"}

    return app
