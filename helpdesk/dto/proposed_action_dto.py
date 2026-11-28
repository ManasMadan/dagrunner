"""The one action a tool pause asks the admin about."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """The tool the assistant wants to run, the noun its buttons use and the arguments it chose."""

    tool: str
    label: str
    args: JsonObject
