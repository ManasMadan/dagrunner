"""The report file a child process leaves for its worker."""

from pathlib import Path

import pytest

from core.errors import BaseError
from modules.runs import Finished, NodeFailed, Paused, SegmentReport, Stopped
from modules.workers import MalformedReport
from modules.workers.services.segment_report_file import read_report, write_report

ERROR = BaseError("boom", type="RuntimeError", permanent=False, node="b", traceback="tb")
REPORTS: list[SegmentReport] = [
    Finished({"ran": ["a"], "n": 1.5}),
    Paused("gate", {"question": "carry on?"}, "i-1"),
    Stopped(("heavy", "slot")),
    NodeFailed("b", ERROR),
    NodeFailed(None, BaseError("gone", type="no_graph", permanent=True)),
]


@pytest.mark.parametrize("report", REPORTS)
def test_a_report_round_trips_and_a_missing_file_reads_as_none(
    tmp_path: Path, report: SegmentReport
) -> None:
    """What is written reads back equal, through a rename, and no file reads as None."""
    path = tmp_path / "report.json"
    assert read_report(path) is None
    write_report(path, report)
    assert read_report(path) == report
    assert [p.name for p in tmp_path.iterdir()] == ["report.json"]  # no temporary file is left


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"kind": "finished"}',
        '{"kind": "nope"}',
        '{"kind": "node_failed", "node": null, "error": null}',
        '{"kind": "node_failed", "node": null, "error": {"type": "x"}}',
    ],
)
def test_a_report_that_does_not_parse_is_refused(tmp_path: Path, text: str) -> None:
    """Text that is not a report raises MalformedReport naming the file."""
    path = tmp_path / "report.json"
    path.write_text(text)
    with pytest.raises(MalformedReport, match=r"report\.json"):
        read_report(path)
