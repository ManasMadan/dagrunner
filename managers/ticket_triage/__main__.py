"""Run ticket_triage on this machine: `python -m managers.ticket_triage --input ticket.json`.

It uses LangGraph's in-memory checkpointer and needs no broker or database (spec section 21).
The final state is written to stdout as one JSON line, after any log lines.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, TypeAdapter

from core.types import JsonObject
from managers.ticket_triage.graph import build
from modules.graph.services.local_runner import run_locally

_INPUT = TypeAdapter[JsonObject](JsonObject)


class _Arguments(BaseModel):
    """The command line, typed: argparse hands its values back untyped."""

    input: Path
    decision: Literal["approve", "reject"] | None


def main() -> None:
    """Read the ticket file, run the graph, and write how it ended."""
    parser = argparse.ArgumentParser(prog="python -m managers.ticket_triage")
    parser.add_argument("--input", type=Path, required=True, help="a JSON file: {ticket: ...}")
    parser.add_argument("--decision", choices=["approve", "reject"], help="answer to a pause")
    arguments = _Arguments.model_validate(vars(parser.parse_args()))
    graph_input = _INPUT.validate_json(arguments.input.read_bytes())
    result = run_locally(build, graph_input, arguments.decision)
    sys.stdout.write(json.dumps({"state": result.state, "values": result.values}) + "\n")


if __name__ == "__main__":
    main()
