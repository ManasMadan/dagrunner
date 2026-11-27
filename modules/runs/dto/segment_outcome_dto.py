"""What a segment can end as.

A child process may only report the first four. The worker parent adds `Cancelled` and
`Released`, because only it knows it stopped the child for a cancel or a shutdown.
"""

from modules.runs.dto.cancelled_dto import Cancelled
from modules.runs.dto.finished_dto import Finished
from modules.runs.dto.node_failed_dto import NodeFailed
from modules.runs.dto.paused_dto import Paused
from modules.runs.dto.released_dto import Released
from modules.runs.dto.stopped_dto import Stopped

type SegmentReport = Finished | Paused | Stopped | NodeFailed
type SegmentOutcome = SegmentReport | Cancelled | Released
