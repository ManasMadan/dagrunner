import pytest

from modules.graph.errors import InvalidProgress
from modules.graph.services.report_progress import report_progress
from modules.graph.services.segment_bound import segment_bound
from modules.graph.tests.node_graphs import NOW, KeptProgress, binding, run_one_node
from modules.runs import Progress


def test_report_progress_reaches_the_sink() -> None:
    """A report names the node it came from and the time on the segment's clock."""
    kept = KeptProgress()
    with segment_bound(binding(progress=kept)):
        run_one_node("transcode", lambda: report_progress(3, 10))
        run_one_node("transcode", lambda: report_progress(10, 10, "done"))
    assert kept.reports == [
        Progress("transcode", 3, 10, None, at=NOW),
        Progress("transcode", 10, 10, "done", at=NOW),
    ]


@pytest.mark.parametrize(("done", "total"), [(-1, 3), (4, 3), (0, 0)])
def test_report_progress_refuses_numbers_that_make_no_sense(done: int, total: int) -> None:
    """Done must lie between 0 and a total of at least 1."""
    kept = KeptProgress()
    with segment_bound(binding(progress=kept)), pytest.raises(InvalidProgress):
        run_one_node("transcode", lambda: report_progress(done, total))
    assert kept.reports == []
