import json
import subprocess
import sys
from pathlib import Path

from pydantic import TypeAdapter

from core.types import JsonObject


def test_main_prints_the_final_state(tmp_path: Path) -> None:
    """`python -m managers.video_transcode` runs version 1 locally and prints its final state."""
    video = tmp_path / "video.json"
    video.write_text(json.dumps({"video_id": "v9", "chunks": 2, "work_per_chunk": 5}))
    done = subprocess.run(
        [sys.executable, "-m", "managers.video_transcode", "--input", str(video)],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    final = TypeAdapter(JsonObject).validate_json(done.stdout.splitlines()[-1])
    assert final["summary"] == {"video_id": "v9", "encoded": 2}
    assert final["chunk_ids"] == [1, 2]
