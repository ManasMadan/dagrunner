"""The error raised when a settings file cannot be registered."""

from typing import Literal

from modules.workflows.errors.base_error import WorkflowsError

type RegistrationCode = Literal[
    "invalid_file",
    "unknown_node",
    "no_pool",
    "unknown_pool",
    "resources_exceed_pool",
    "duplicate_schedule",
    "invalid_cron",
    "invalid_schedule_input",
    "step_spans_pools",
    "limited_node_not_alone",
    "no_graph",
    "not_a_graph",
    "changed_without_version_bump",
]


class RegistrationError(WorkflowsError):
    """A settings file cannot be registered. `code` says why in one word, `detail` in full.

    The message starts with the code, then the detail.
    """

    type = "registration_error"
    code: RegistrationCode
    detail: str

    def __init__(self, code: RegistrationCode, detail: str) -> None:
        """Keep the code and the detail; the message is both."""
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")
