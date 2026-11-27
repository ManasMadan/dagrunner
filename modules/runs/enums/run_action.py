"""What a caller may ask of a run over the API."""

from enum import StrEnum


class RunAction(StrEnum):
    """An action a caller can take on a run; each is one or more run events (spec 17)."""

    APPROVE = "approve"
    CANCEL = "cancel"
    REJECT = "reject"
    REPLAY = "replay"
