"""The API in-process, over the test's own database and vhost."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from apps.api.app import create_app
from apps.platform import Platform
from tests.support.platform import fake_clock
from tests.support.run_states import RunStates


@pytest.fixture
def api(platform: Platform) -> Iterator[TestClient]:
    """A client of the app built on the test's platform."""
    with TestClient(create_app(platform)) as client:
        yield client


@pytest.fixture
def runs(platform: Platform) -> RunStates:
    """Puts runs in the states a test needs, through the platform's own transitioner."""
    return RunStates(platform.uow_factory, platform.transitioner, fake_clock(platform))
