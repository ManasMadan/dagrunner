"""How a graph run on a developer's machine ended."""

from dataclasses import dataclass
from typing import Literal

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class LocalResult:
    """How `run_locally` ended, and the values that go with it.

    `values` is the final state when the run succeeded or was rejected, and the approval
    payload when it is awaiting approval.
    """

    state: Literal["succeeded", "rejected", "awaiting_approval"]
    values: JsonObject
