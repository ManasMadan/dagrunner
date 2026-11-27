"""What a submit returns."""

from dataclasses import dataclass

from modules.runs.dto.run_dto import Run


@dataclass(frozen=True, slots=True)
class SubmitResult:
    """The run, and whether it is the earlier run of a repeated idempotent request."""

    run: Run
    replayed: bool
