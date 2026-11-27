"""Drive every API operation from the OpenAPI document (spec section 22).

Schemathesis reads the app's own document, generates requests for every operation, valid and
invalid, and sends them to the app, served on loopback in this process over the test's own
database and vhost. It runs every check Schemathesis has by default, so it fails on any 5xx,
on any answer whose status, media type, headers or body the document does not declare, and
on a request the document allows being refused.

I run Schemathesis's command line rather than its pytest plugin: the plugin's decorator and
its `Case` are typed too loosely for the strict type check every test here passes.

Every operation is reached with data it can act on. A submit of the documented example creates
a run, and the links on its answer carry the run ID on to the operations on one run. A run
waiting for approval and a failed run are made beforehand and named in the configuration, so
an approval and a replay can succeed rather than only meet a 404 or a 409.
"""

import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from apps.api.app import create_app
from apps.platform import Platform
from core.errors import BaseError
from modules.graph.services.shape_of import shape_of
from modules.runs import RunEvent
from modules.workflows import discover_workflows, load_pools
from modules.workflows.workflows_module import build_register_workflows
from tests.support.platform import fake_clock
from tests.support.registration import DEFAULTS
from tests.support.run_states import RunStates
from tests.support.serving import free_port, wait_until_healthy

pytestmark = pytest.mark.fuzz

REPO = Path(__file__).parents[2]
SCHEMATHESIS = Path(sys.executable).parent / "schemathesis"
EXAMPLES_PER_OPERATION = 25
RUN_TIMEOUT_S = 600


# Links are the four the document declares; Schemathesis's guessed links are off, so the test
# can check that every declared one was followed.
#
# The one place a schema-valid submit is rightly refused with 422: an idempotency key that the
# tenant used before for another body (spec 17). The check that valid data is accepted would
# call that a bug, so for this operation alone 422 counts as an answer it may give.
CONFIG = """\
[phases.stateful.inference]
algorithms = []

[[operations]]
include-operation-id = "decide_approval"
parameters = {{ run_id = "{paused}" }}

[[operations]]
include-operation-id = "replay_run"
parameters = {{ run_id = "{failed}" }}

[[operations]]
include-operation-id = "submit_run"
checks.positive_data_acceptance.expected-statuses = ["2xx", "404", "409", "422"]
"""


@pytest.fixture
def config_file(platform: Platform, tmp_path: Path) -> Path:
    """Make a run waiting for approval and a failed run, and name them in the configuration."""
    runs = RunStates(platform.uow_factory, platform.transitioner, fake_clock(platform))
    paused = runs.paused()
    failed = runs.fire(runs.running(), RunEvent.FAIL, {"error": BaseError("boom", node="a")})
    path = tmp_path / "schemathesis.toml"
    path.write_text(CONFIG.format(paused=paused.id, failed=failed.id))
    return path


@pytest.fixture
def served(platform: Platform) -> Iterator[str]:
    """Serve the app on a free loopback port in a thread; yield its base URL.

    The real `ticket_triage` workflow is registered beside the samples, because the documented
    example of a submit names it.
    """
    discover_workflows("managers")
    register = build_register_workflows(
        platform.uow_factory,
        load_pools(REPO / "workflows" / "pools.yaml"),
        DEFAULTS,
        platform.clock,
        shape_of,
    )
    register.execute([REPO / "workflows" / "ticket_triage.yaml"])
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(platform), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        wait_until_healthy(f"{base}/healthz")
        yield base
    finally:
        server.should_exit = True
        thread.join()


def test_no_operation_answers_5xx_or_breaks_its_schema(served: str, config_file: Path) -> None:
    """Every generated request gets an answer the document describes, and never a 5xx."""
    command = [
        str(SCHEMATHESIS),
        "--config-file",
        str(config_file),
        "run",
        f"{served}/openapi.json",
        "--max-examples",
        str(EXAMPLES_PER_OPERATION),
        "--no-color",
    ]
    done = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT_S
    )
    report = done.stdout + done.stderr
    assert done.returncode == 0, report
    # Every operation was reached with data it could act on, and every link was followed.
    assert "Missing test data" not in report, report
    assert "API Links:    4 covered / 4 selected" in report, report
