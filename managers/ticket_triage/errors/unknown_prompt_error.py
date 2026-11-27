"""The error the mock responder raises for a prompt it has no rule for."""

from managers.ticket_triage.errors.base_error import TriageError


class UnknownPrompt(TriageError):
    """The mock responder was sent a prompt that is not one of the two this manager writes.

    Guessing an answer would hide a mismatch between the nodes and the mock, so it raises.
    """

    type = "unknown_prompt"
    permanent = True

    def __init__(self, first_line: str) -> None:
        """Name the prompt by its first line."""
        super().__init__(f"the mock has no rule for a prompt starting {first_line!r}")
