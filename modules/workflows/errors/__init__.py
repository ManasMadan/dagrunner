"""The errors the workflows module raises."""

from modules.workflows.errors.base_error import WorkflowsError
from modules.workflows.errors.empty_step_error import EmptyStep
from modules.workflows.errors.invalid_input_error import InvalidInput
from modules.workflows.errors.not_a_graph_error import NotAGraph
from modules.workflows.errors.registration_error import RegistrationCode, RegistrationError
from modules.workflows.errors.step_rule_violation_error import StepRuleCode, StepRuleViolation
from modules.workflows.errors.unknown_version_error import UnknownVersion
from modules.workflows.errors.unknown_workflow_error import UnknownWorkflow
from modules.workflows.errors.workflow_already_registered_error import WorkflowAlreadyRegistered
from modules.workflows.errors.workflow_version_not_available_error import (
    WorkflowVersionNotAvailable,
)

__all__ = [
    "EmptyStep",
    "InvalidInput",
    "NotAGraph",
    "RegistrationCode",
    "RegistrationError",
    "StepRuleCode",
    "StepRuleViolation",
    "UnknownVersion",
    "UnknownWorkflow",
    "WorkflowAlreadyRegistered",
    "WorkflowVersionNotAvailable",
    "WorkflowsError",
]
