"""The errors the graph module defines."""

from modules.graph.errors.approval_payload_not_json_error import ApprovalPayloadNotJson
from modules.graph.errors.base_error import GraphError
from modules.graph.errors.invalid_decision_error import InvalidDecision
from modules.graph.errors.invalid_progress_error import InvalidProgress
from modules.graph.errors.not_in_segment_error import NotInSegment
from modules.graph.errors.parallel_approvals_error import ParallelApprovals

__all__ = [
    "ApprovalPayloadNotJson",
    "GraphError",
    "InvalidDecision",
    "InvalidProgress",
    "NotInSegment",
    "ParallelApprovals",
]
