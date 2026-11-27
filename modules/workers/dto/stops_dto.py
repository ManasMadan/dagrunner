"""Where a segment must stop."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Stops:
    """The nodes a segment stops before and after, sorted, as LangGraph's run-time settings.

    `before` holds every node another pool runs or that has a limit, except the nodes the
    segment starts at; `after` holds every limited node, so a limited node runs alone.
    """

    before: tuple[str, ...]
    after: tuple[str, ...]
