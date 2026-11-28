"""The errors the helpdesk manager defines."""

from managers.helpdesk.errors.base_error import HelpdeskError
from managers.helpdesk.errors.unknown_prompt_error import UnknownPrompt
from managers.helpdesk.errors.unusable_response_error import UnusableResponse

__all__ = ["HelpdeskError", "UnknownPrompt", "UnusableResponse"]
