"""Where a segment stops: before another pool's or a limited node, and after a limited one."""

from core.types import TenantId
from modules.workers import Stops, plan_stops
from modules.workflows import NodeConcurrency, NodeSettings
from tests.support.builders import RETRY, snapshot

LIMIT = NodeConcurrency(max=1, per_tenant_max=None, per_tenant_overrides={TenantId("b"): 2})
# a and d on 1c0.5m, heavy on 2c2m, slot on 1c0.5m with a limit
SNAP = snapshot(
    nodes={
        "a": NodeSettings("a", "1c0.5m", None, RETRY, 300.0, None),
        "d": NodeSettings("d", "1c0.5m", None, RETRY, 300.0, None),
        "heavy": NodeSettings("heavy", "2c2m", None, RETRY, 300.0, None),
        "slot": NodeSettings("slot", "1c0.5m", None, RETRY, 300.0, LIMIT),
    }
)


def test_plan_stops() -> None:
    """Other pools and limited nodes stop the segment, unless the segment starts there."""
    assert plan_stops(SNAP, "1c0.5m", ["a"]) == Stops(before=("heavy", "slot"), after=("slot",))
    assert plan_stops(SNAP, "1c0.5m", ["slot"]) == Stops(before=("heavy",), after=("slot",))
    assert plan_stops(SNAP, "2c2m", ["heavy"]) == Stops(before=("a", "d", "slot"), after=("slot",))
