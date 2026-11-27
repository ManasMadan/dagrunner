"""What the node helpers need to know about the segment that is running."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import NoReturn

from core.clock import Clock
from core.types import RunId, TenantId
from modules.graph.protocols.progress_sink_protocol import ProgressSink


@dataclass(frozen=True, slots=True)
class SegmentBinding:
    """The run a segment belongs to, and the pieces the node helpers reach through.

    `node_attempts` holds the failed attempts so far per node, as the run row counts them.
    `faults` holds the `FAULTS` entries, and `exit` ends the process when one of them fires.
    """

    run_id: RunId
    tenant_id: TenantId
    workflow: str
    node_attempts: Mapping[str, int]
    faults: frozenset[str]
    progress: ProgressSink
    clock: Clock
    exit: Callable[[int], NoReturn]
