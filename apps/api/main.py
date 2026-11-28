"""Serve the HTTP API (spec 17): `python -m apps.api.main [--host H] [--port N]`.

It listens on loopback unless told otherwise; the container passes `--host 0.0.0.0` so its
published port reaches it.

It never imports workflow code: everything it needs about a workflow is in the snapshot
registered for it (spec 6, point 17). SIGTERM stops uvicorn, which finishes the requests in
flight, and then the platform is closed.
"""

import argparse
import sys
from collections.abc import Sequence

import uvicorn
from pydantic import BaseModel, Field

from apps.api.app import create_app
from apps.platform import build_platform
from core.config.settings import get_settings
from core.logging import configure_logging
from core.process import ShutdownFlag, install_sigterm_handler
from modules.telemetry.services.log_processors import log_processors
from modules.telemetry.services.setup_telemetry import setup_telemetry

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000


class _Args(BaseModel):
    """The command line, parsed."""

    host: str
    port: int = Field(ge=1, le=65535)


def main(argv: Sequence[str] | None = None) -> int:
    """Serve until SIGTERM, then close the platform and exit 0."""
    parser = argparse.ArgumentParser(description="Serve the dagrunner HTTP API.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", default=DEFAULT_PORT)
    args = _Args.model_validate(vars(parser.parse_args(argv)))
    # uvicorn stops gracefully on SIGTERM, then raises the signal again under the handler that
    # was there before it started. With this one there, that second SIGTERM only sets a flag,
    # so the platform below is closed and the process exits 0 instead of dying by the signal.
    install_sigterm_handler(ShutdownFlag())
    settings = get_settings()
    # Before the platform and the app: psycopg is instrumented before the first connection, and
    # FastAPI traces its requests on the provider installed here.
    exporting = setup_telemetry(
        "api",
        settings.service_namespace,
        settings.otel_exporter_otlp_endpoint,
        settings.otel_export_timeout_s,
    )
    configure_logging(settings.log_level, log_processors(exporting=exporting))
    platform = build_platform(settings)
    try:
        # No logging config of uvicorn's own: its loggers then reach the root handler that
        # `configure_logging` set, so its access and error lines are JSON like the rest.
        uvicorn.run(create_app(platform), host=args.host, port=args.port, log_config=None)
    finally:
        platform.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
