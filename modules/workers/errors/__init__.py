"""The errors the workers module raises."""

from modules.workers.errors.base_error import WorkersError
from modules.workers.errors.malformed_report_error import MalformedReport
from modules.workers.errors.paused_without_decision_error import PausedWithoutDecision
from modules.workers.errors.result_not_json_error import ResultNotJson

__all__ = ["MalformedReport", "PausedWithoutDecision", "ResultNotJson", "WorkersError"]
