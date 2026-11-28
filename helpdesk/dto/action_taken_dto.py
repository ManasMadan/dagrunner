"""An action the workflow ran, as a delivery reports it."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ActionTaken:
    """The tool the workflow ran after the admin approved it, its button label and the
    reference the outside service gave it."""

    tool: str
    label: str
    reference: str
