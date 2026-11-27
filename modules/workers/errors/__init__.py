"""The errors the workers module raises or records."""

from modules.workers.errors.base_error import WorkersError
from modules.workers.errors.child_killed_error import ChildKilled
from modules.workers.errors.malformed_report_error import MalformedReport
from modules.workers.errors.no_result_error import NoResult
from modules.workers.errors.node_timed_out_error import NodeTimedOut
from modules.workers.errors.out_of_memory_error import OutOfMemory
from modules.workers.errors.paused_without_decision_error import PausedWithoutDecision
from modules.workers.errors.result_not_json_error import ResultNotJson
from modules.workers.errors.worker_lost_error import WorkerLost

__all__ = [
    "ChildKilled",
    "MalformedReport",
    "NoResult",
    "NodeTimedOut",
    "OutOfMemory",
    "PausedWithoutDecision",
    "ResultNotJson",
    "WorkerLost",
    "WorkersError",
]
