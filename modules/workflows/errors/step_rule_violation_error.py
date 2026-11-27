"""The error raised when nodes that would run in one step break the step rule."""

from typing import Literal

from modules.workflows.errors.base_error import WorkflowsError

type StepRuleCode = Literal["step_spans_pools", "limited_node_not_alone"]


class StepRuleViolation(WorkflowsError):
    """Nodes that would run in one step break the rule of spec section 6, point 4.

    The message starts with the code; `detail` is the rest, for a caller that wraps it.
    """

    type = "step_rule_violation"
    code: StepRuleCode
    detail: str

    def __init__(self, code: StepRuleCode, detail: str) -> None:
        """Keep the code and the detail; the message is both."""
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}")
