from pathlib import Path

from core.types import JsonObject
from managers.video_transcode.graph import build, build_v2
from modules.graph.services.local_runner import run_locally
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import NodeDefaults, Resources, build_snapshot, load_workflow_file
from modules.workflows.services.check_input import input_problems
from modules.workflows.services.load_pools import load_pools
from modules.workflows.services.workflow_registry import get_builder

ROOT = Path(__file__).resolve().parents[3]
POOLS = load_pools(ROOT / "workflows" / "pools.yaml")
DEFAULTS = NodeDefaults(timeout_s=300.0, retry=RetrySettings(3, 1.0, 2.0, 60.0))
VIDEO: JsonObject = {"video_id": "v1", "chunks": 4, "work_per_chunk": 10}


def test_version_1_runs_split_transcode_publish() -> None:
    """Version 1 encodes every chunk and publishes a summary, with no verify step."""
    result = run_locally(build, VIDEO, None)
    assert result.state == "succeeded"
    assert result.values["summary"] == {"video_id": "v1", "encoded": 4}
    assert result.values["chunk_ids"] == [1, 2, 3, 4]


def test_version_2_also_verifies() -> None:
    """Version 2 re-hashes a chunk before publishing, and a match lets the run finish."""
    result = run_locally(build_v2, VIDEO, None)
    assert result.state == "succeeded"
    assert "verified" not in result.values
    assert result.values["summary"] == {"video_id": "v1", "encoded": 4}


def test_both_versions_declare_the_video_as_their_input() -> None:
    """The input schema names the three input keys and their types, nothing a node writes."""
    for builder in (build, build_v2):
        schema = shape_of(builder()).input_schema
        assert schema is not None
        # The schema is part of each version's content hash, so its fields are pinned here.
        assert schema["required"] == ["video_id", "chunks", "work_per_chunk"]
        assert (schema["title"], schema["properties"]) == (
            "VideoInput",
            {
                "video_id": {"title": "Video Id", "type": "string"},
                "chunks": {"title": "Chunks", "type": "integer"},
                "work_per_chunk": {"title": "Work Per Chunk", "type": "integer"},
            },
        )
        assert input_problems(schema, VIDEO) == []
        assert input_problems(schema, {**VIDEO, "chunks": "4"}) == [
            'chunks: "4" is not of type "integer"'
        ]


def test_both_versions_are_registered() -> None:
    """Version 1 and version 2 are found by name, so a run pinned to either can resume."""
    assert get_builder("video_transcode", 1) is build
    assert get_builder("video_transcode", 2) is build_v2


def test_the_yaml_registers_against_both_versions() -> None:
    """Each settings file matches its graph, and transcode runs alone on the bigger pool."""
    files = (
        (ROOT / "workflows" / "video_transcode.yaml", build, 1, ["publish", "split", "transcode"]),
        (
            ROOT / "workflows" / "next" / "video_transcode.yaml",
            build_v2,
            2,
            ["publish", "split", "transcode", "verify"],
        ),
    )
    for path, builder, version, nodes in files:
        snap = build_snapshot(load_workflow_file(path), shape_of(builder()), POOLS, DEFAULTS)
        transcode = snap.nodes["transcode"]
        assert transcode.concurrency is not None
        assert (transcode.runs_on, transcode.resources, transcode.concurrency.max) == (
            "2c2m",
            Resources(2000, 1073741824),
            1,
        )
        assert transcode.timeout_s == 600.0
        others = {name: node.runs_on for name, node in snap.nodes.items() if name != "transcode"}
        assert set(others.values()) == {"1c0.5m"}
        assert (snap.name, snap.version, sorted(snap.nodes)) == ("video_transcode", version, nodes)
        assert [(s.name, s.cron, s.tenant_id) for s in snap.schedules] == [
            ("demo-every-minute", "* * * * *", "demo")
        ]
