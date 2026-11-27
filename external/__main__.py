"""Run the simulated external service: `python -m external`."""

import time

import uvicorn

from core.clock import SystemClock
from core.config import load_settings
from external.external_module import create_app, open_store
from external.schemas.external_settings import ExternalSettings


def main() -> None:
    """Read the settings, open the store and serve the app until stopped."""
    settings = load_settings(ExternalSettings)
    app = create_app(open_store(settings.external_db_path), SystemClock(), time.sleep)
    uvicorn.run(app, host=settings.external_host, port=settings.external_port, log_config=None)


main()
