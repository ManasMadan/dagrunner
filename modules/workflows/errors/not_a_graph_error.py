"""The error raised when a builder's result is not a graph the platform can read."""

from modules.workflows.errors.base_error import WorkflowsError


class NotAGraph(WorkflowsError):
    """A registered builder returned something that is not a LangGraph graph I can read.

    `modules/graph/services/shape_of.py` raises it, but it lives here so that callers can catch
    it without importing LangGraph.
    """

    type = "not_a_graph"
    # The builder returns the same thing on every attempt, so trying again cannot help.
    permanent = True
