"""The run's events, named exactly as in section 9 of the design."""

from enum import StrEnum


class RunEvent(StrEnum):
    """A named thing that happens to a run. Firing one is the only way a run changes state."""

    ADMIT = "admit"
    DISPATCH = "dispatch"
    CLAIM = "claim"
    HAND_OFF = "hand_off"
    PAUSE_FOR_APPROVAL = "pause_for_approval"
    SUCCEED = "succeed"
    SCHEDULE_RETRY = "schedule_retry"
    FAIL = "fail"
    RELEASE = "release"
    REQUEST_CANCEL = "request_cancel"
    CONFIRM_CANCEL = "confirm_cancel"
    RETRY_DUE = "retry_due"
    APPROVE = "approve"
    REJECT = "reject"
    CANCEL = "cancel"
    REPLAY = "replay"


# A finished run is done with its work. Three of these are final; `failed` is finished but a
