"""The errors the ticket_triage manager defines."""

from managers.ticket_triage.errors.base_error import TriageError
from managers.ticket_triage.errors.unknown_prompt_error import UnknownPrompt
from managers.ticket_triage.errors.unusable_classification_error import UnusableClassification

__all__ = ["TriageError", "UnknownPrompt", "UnusableClassification"]
