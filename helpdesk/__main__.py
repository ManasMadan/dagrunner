"""Run the helpdesk: `python -m helpdesk`."""

import httpx
import uvicorn

from core.clock import SystemClock
from core.config import load_settings
from helpdesk.helpdesk_module import create_app, open_store
from helpdesk.schemas.helpdesk_settings import HelpdeskSettings
from helpdesk.services.dagrunner_client import DagrunnerClient

# How long one call to dagrunner's API may take before the page says it is unavailable.
PLATFORM_TIMEOUT_S = 10.0


def main() -> None:
    """Read the settings, open the store and serve the app until stopped."""
    settings = load_settings(HelpdeskSettings)
    http = httpx.Client(base_url=settings.dagrunner_api_url, timeout=PLATFORM_TIMEOUT_S)
    app = create_app(open_store(settings.helpdesk_db_path), DagrunnerClient(http), SystemClock())
    uvicorn.run(app, host=settings.helpdesk_host, port=settings.helpdesk_port, log_config=None)


main()
