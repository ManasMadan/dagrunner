"""The one action a proposal suggests."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """The tool the assistant suggests, the noun its buttons use and the arguments it chose."""

    tool: str
    label: str
    args: JsonObject
