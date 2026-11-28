import json
import logging
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from pydantic import TypeAdapter

from core.logging import (
    bind_context,
    clear_context,
    configure_logging,
    setup_logger,
    unbind_context,
)
from core.logging.logger import log_uncaught

JSON_OBJECT = TypeAdapter(dict[str, object])

# Built at import, as a module's logger is, to show it still writes to the stdout a test captures
# and follows a later `configure_logging`.
module_logger = setup_logger("module")


@pytest.fixture(autouse=True)
def fresh_logging() -> Iterator[None]:
    """Start and end each test with nothing bound and the default configuration."""
    clear_context()
    configure_logging()
    yield
    clear_context()
    configure_logging()


def last_line(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    """Parse the last line written to stdout as a JSON object."""
    return JSON_OBJECT.validate_json(capsys.readouterr().out.strip().splitlines()[-1])


def test_json_line_carries_bound_ids(capsys: pytest.CaptureFixture[str]) -> None:
    bind_context(run_id="r1", node="draft", tenant_id="t1")
    setup_logger("x").info("node_started", attempt=1)
    line = last_line(capsys)
    assert (line["event"], line["run_id"], line["node"], line["attempt"]) == (
        "node_started",
        "r1",
        "draft",
        1,
    )
    assert (line["level"], line["logger"]) == ("info", "x")


def test_cleared_context_is_not_logged(capsys: pytest.CaptureFixture[str]) -> None:
    bind_context(run_id="r1")
    clear_context()
    module_logger.warning("idle")
    line = last_line(capsys)
    assert (line["event"], line["logger"], line["level"]) == ("idle", "module", "warning")
    assert "run_id" not in line


def test_timestamp_is_utc_iso(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logger("x").info("tick")
    timestamp = last_line(capsys)["timestamp"]
    assert isinstance(timestamp, str)
    assert datetime.fromisoformat(timestamp).utcoffset() == timedelta(0)


def test_an_exception_is_logged_as_structured_data(capsys: pytest.CaptureFixture[str]) -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        setup_logger("x").exception("node_failed")
    line = last_line(capsys)
    assert line["event"] == "node_failed"
    assert "boom" in json.dumps(line["exception"])


def test_debug_is_filtered_at_info(capsys: pytest.CaptureFixture[str]) -> None:
    module_logger.debug("hidden")
    assert capsys.readouterr().out == ""


def test_debug_shows_once_configured_for_it(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("DEBUG")
    module_logger.debug("shown")
    assert last_line(capsys)["event"] == "shown"


def test_a_bound_logger_adds_its_fields_at_every_level(capsys: pytest.CaptureFixture[str]) -> None:
    logger = setup_logger("x").bind(segment=2).bind(pool="2c2m")
    logger.error("claim_failed")
    error = last_line(capsys)
    logger.critical("worker_lost")
    critical = last_line(capsys)
    assert (error["level"], error["segment"], error["pool"]) == ("error", 2, "2c2m")
    assert (critical["level"], critical["segment"], critical["logger"]) == ("critical", 2, "x")


def test_unbound_fields_are_not_logged_and_the_rest_stay(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Unbinding `node` and `attempt` keeps `run_id` on the lines that follow."""
    bind_context(run_id="r1", node="draft", attempt=2)
    unbind_context("node", "attempt")
    setup_logger("x").info("between_nodes")
    line = last_line(capsys)
    assert line["run_id"] == "r1"
    assert "node" not in line
    assert "attempt" not in line


def test_a_standard_library_record_is_written_as_the_same_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """uvicorn's access lines come through the standard library and leave as JSON with context."""
    bind_context(run_id="r1")
    logging.getLogger("uvicorn.access").info('%s - "%s %s" %d', "127.0.0.1:5000", "GET", "/", 200)
    line = last_line(capsys)
    assert (line["event"], line["logger"], line["level"], line["run_id"]) == (
        '127.0.0.1:5000 - "GET /" 200',
        "uvicorn.access",
        "info",
        "r1",
    )
    assert "_record" not in line


def test_configuring_twice_keeps_one_root_handler(capsys: pytest.CaptureFixture[str]) -> None:
    """A second `configure_logging` changes the format rather than writing every line twice."""
    configure_logging("DEBUG")
    logging.getLogger("lib").debug("once")
    assert capsys.readouterr().out.count('"once"') == 1


def test_an_uncaught_exception_is_logged_as_one_json_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The hook `configure_logging` installs writes a crash as a structured line."""
    assert sys.excepthook is log_uncaught
    try:
        raise RuntimeError("no database")
    except RuntimeError as error:
        log_uncaught(RuntimeError, error, error.__traceback__)
    line = last_line(capsys)
    assert (line["event"], line["level"], line["logger"]) == (
        "process_crashed",
        "critical",
        "uncaught",
    )
    assert "no database" in json.dumps(line["exception"])
