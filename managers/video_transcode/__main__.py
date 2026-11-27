"""Run video_transcode on this machine: `python -m managers.video_transcode --input video.json`.

It runs version 1 with LangGraph's in-memory saver, with no broker or database, and writes the
final state as the last line of stdout, after the log lines.
"""

import argparse
import json
import sys
from pathlib import Path

from pydantic import TypeAdapter

from core.types import JsonObject
from managers.video_transcode.graph import build
from modules.graph.services.local_runner import run_locally

_JSON_OBJECT = TypeAdapter[JsonObject](JsonObject)


class _Args(argparse.Namespace):
    """The parsed command line, typed."""

    input: Path


def main() -> None:
    """Read the input file, run the graph and write its final state."""
    parser = argparse.ArgumentParser(prog="python -m managers.video_transcode")
    parser.add_argument("--input", type=Path, required=True, help="a JSON file with the video")
    args = parser.parse_args(namespace=_Args())
    result = run_locally(build, _JSON_OBJECT.validate_json(args.input.read_bytes()), None)
    sys.stdout.write(json.dumps(result.values) + "\n")


main()
