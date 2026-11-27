"""The extra scenarios of spec section 22: a crash inside a node, pools, progress, a kill and
a cancel mid-transcode, the node limit and version pinning.

The version test registers version 2 of video_transcode, which every later submit in this
module's stack would then get, so it stays last in the file.
"""

from collections import Counter
from datetime import datetime

import pytest

from modules.runs.schemas.run_detail import RunDetail
from tests.e2e.harness import Stack

pytestmark = pytest.mark.e2e

LOW = {"subject": "Invoice question", "description": "I was charged twice this month."}
# About a third of a second of hashing per chunk, outside coverage.
WORK = 1_000_000


def video(tenant: str, chunks: int) -> dict[str, object]:
    """A video_transcode submit body for the tenant, on whichever version is latest."""
    return {
        "workflow": "video_transcode",
        "tenant_id": tenant,
        "input": {"video_id": tenant, "chunks": chunks, "work_per_chunk": WORK},
    }


def events(run: RunDetail) -> list[str]:
    """The names of the events fired on the run, in order."""
    return [entry.event for entry in run.history]


def nodes(run: RunDetail) -> list[str]:
    """The nodes the run has a step for, in order."""
    return [step.node for step in run.steps]


def fired_at(run: RunDetail, event: str, nth: int) -> datetime:
    """When the `nth` (counted from 0) `event` was fired on the run."""
    return [entry.at for entry in run.history if entry.event == event][nth]


def chunks_done(run: RunDetail) -> int:
    """How many chunks transcode has reported done; 0 before it reports."""
    if run.progress is None or run.progress.node != "transcode":
        return 0
    return run.progress.done


def transcoding(run: RunDetail) -> bool:
    """Say whether transcode has reported at least one chunk done."""
    return chunks_done(run) >= 1


def test_a_crash_inside_draft_still_finishes(stack: Stack, tenant: str) -> None:
    """The segment dies inside draft after the LLM answered; the retry finishes the run and
    classify, done before the crash, is not run again."""
    stack.start_worker("1c0.5m", FAULTS="ticket_triage.draft:after_llm@1")
    body = {"workflow": "ticket_triage", "tenant_id": tenant, "input": {"ticket": LOW}}
    run_id = str(stack.submit(body).run_id)
    run = stack.wait_for(run_id, "succeeded", timeout_s=60)
    assert nodes(run) == ["classify", "draft", "draft", "send"]
    assert [step.outcome for step in run.steps if step.node == "draft"] == ["failed", "succeeded"]
    assert len(stack.log_lines("llm_usage", run_id=run_id, node="classify")) == 1
    assert len(stack.deliveries(run_id)) == 1


def test_a_video_run_crosses_pools_and_shows_its_progress(stack: Stack, tenant: str) -> None:
    """split and publish run on the small pool and transcode on the big one, so the run is
    handed off twice; while transcode runs, its progress shows part of the chunks done."""
    stack.start_worker("1c0.5m")
    stack.start_worker("2c2m")
    run_id = str(stack.submit(video(tenant, 6)).run_id)
    seen = stack.wait_until(run_id, transcoding, "transcode progress")
    assert seen.progress is not None
    assert seen.progress.done < seen.progress.total == 6
    run = stack.wait_for(run_id, "succeeded", timeout_s=60)
    assert events(run).count("hand_off") == 2
    assert [(step.node, step.pool) for step in run.steps] == [
        ("split", "1c0.5m"),
        ("transcode", "2c2m"),
        ("publish", "1c0.5m"),
    ]
    assert run.result is not None
    assert run.result["summary"] == {"video_id": tenant, "encoded": 6}


def test_a_kill_during_transcode_resumes_at_the_right_chunk(stack: Stack, tenant: str) -> None:
    """A worker killed mid-transcode leaves the chunks it saved; the next segment starts at
    the chunk the first had reached, not at chunk 1."""
    stack.start_worker("1c0.5m")
    stack.start_worker("2c2m")
    run_id = str(stack.submit(video(tenant, 8)).run_id)
    seen = stack.wait_until(run_id, lambda run: chunks_done(run) >= 2, "two chunks done")
    reached = chunks_done(seen)
    stack.kill(stack.worker_holding(run_id))
    stack.start_worker("2c2m")
    run = stack.wait_for(run_id, "succeeded", timeout_s=90)
    assert run.history[events(run).index("schedule_retry")].detail["error"] == "worker_lost"
    lines = stack.log_lines("chunk_encoded", run_id=run_id)
    encoded = Counter(line["chunk"] for line in lines)
    # The chunk being encoded at the kill, or one whose result had not been saved yet, may
    # be encoded again; everything before the last chunk reported done may not.
    assert all(encoded[chunk] == 1 for chunk in range(1, reached)), encoded
    later = [line["chunk"] for line in lines if line["segment"] != seen.segment]
    assert later
    assert min(chunk for chunk in later if isinstance(chunk, int)) >= reached
    assert run.result is not None
    assert run.result["summary"] == {"video_id": tenant, "encoded": 8}


def test_cancel_during_transcode_stops_it_promptly(stack: Stack, tenant: str) -> None:
    """A cancel mid-transcode ends the run cancelled within 5 s, and publish never runs."""
    stack.start_worker("1c0.5m")
    stack.start_worker("2c2m")
    run_id = str(stack.submit(video(tenant, 50)).run_id)
    stack.wait_until(run_id, transcoding, "transcode progress")
    assert stack.api.post(f"/runs/{run_id}/cancel").status_code == 202
    run = stack.wait_for(run_id, "cancelled", timeout_s=5)
    assert "publish" not in nodes(run)
    assert run.result is None


def test_a_node_limit_holds_a_second_video_run_back(stack: Stack, tenant: str) -> None:
    """transcode allows one run at a time. With two big workers free, the second run is
    ready for transcode while the first is in it, and is dispatched only once the first
    has left it."""
    stack.start_worker("1c0.5m")
    stack.start_worker("2c2m")
    stack.start_worker("2c2m")
    ids = [str(stack.submit(video(tenant, 15)).run_id) for _ in range(2)]
    runs = [stack.wait_for(run_id, "succeeded", timeout_s=90) for run_id in ids]

    # The first dispatch is to split, the second to transcode; the first hand-off is out of
    # split, the second out of transcode.
    first, second = sorted(runs, key=lambda run: fired_at(run, "dispatch", 1))
    assert fired_at(second, "hand_off", 0) < fired_at(first, "hand_off", 1)
    assert fired_at(second, "dispatch", 1) >= fired_at(first, "hand_off", 1)


def test_a_run_on_version_1_finishes_after_version_2_is_loaded(stack: Stack, tenant: str) -> None:
    """A run started on version 1 is waiting for transcode when version 2 is registered; it
    finishes on version 1, without verify, and a new run gets version 2 and its verify."""
    stack.start_worker("1c0.5m")
    old_id = str(stack.submit(video(tenant, 2)).run_id)
    stack.wait_until(
        old_id, lambda run: run.state == "dispatched" and run.pool == "2c2m", "waiting for 2c2m"
    )
    stack.rerun_setup(stack.workflows / "next" / "video_transcode.yaml")
    stack.start_worker("2c2m")
    old = stack.wait_for(old_id, "succeeded", timeout_s=60)
    assert old.version == 1
    assert nodes(old) == ["split", "transcode", "publish"]
    new = stack.submit(video(tenant, 2))
    assert new.version == 2
    done = stack.wait_for(str(new.run_id), "succeeded", timeout_s=60)
    assert nodes(done) == ["split", "transcode", "verify", "publish"]
