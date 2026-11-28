"""The video_transcode graph, in both of its versions.

Version 1 stays registered beside version 2, so a run pinned to it can still resume or be
replayed after version 2 is loaded (spec section 19).
"""

from typing import Protocol

from langgraph.graph import END, START, StateGraph

from managers.video_transcode.nodes import (
    VideoInput,
    VideoState,
    VideoUpdate,
    publish,
    split,
    transcode,
    verify,
)
from modules.workflows.services.workflow_registry import workflow


class _VideoNode(Protocol):
    """A node: a function of the state that returns an update."""

    def __call__(self, state: VideoState) -> VideoUpdate:
        """Run the node."""
        ...


class _VideoGraph(Protocol):
    """The part of LangGraph's `StateGraph` these builders use, with its loose types pinned."""

    def add_node(self, node: str, action: _VideoNode) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str, end_key: str) -> object:
        """Add an edge."""
        ...


def _video_graph() -> _VideoGraph:
    """Start a graph over `VideoState`."""
    return StateGraph(VideoState, input_schema=VideoInput)


@workflow("video_transcode", version=1)
def build() -> object:
    """Split, transcode, publish."""
    g = _video_graph()
    g.add_node("split", split)
    g.add_node("transcode", transcode)
    g.add_node("publish", publish)
    g.add_edge(START, "split")
    g.add_edge("split", "transcode")
    g.add_edge("transcode", "publish")
    g.add_edge("publish", END)
    return g


@workflow("video_transcode", version=2)
def build_v2() -> object:
    """Split, transcode, verify, publish."""
    g = _video_graph()
    g.add_node("split", split)
    g.add_node("transcode", transcode)
    g.add_node("verify", verify)
    g.add_node("publish", publish)
    g.add_edge(START, "split")
    g.add_edge("split", "transcode")
    g.add_edge("transcode", "verify")
    g.add_edge("verify", "publish")
    g.add_edge("publish", END)
    return g
