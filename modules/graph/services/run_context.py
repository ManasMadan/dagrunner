"""What a node knows about itself: its run, its name, its attempt, and the fault points."""

from dataclasses import dataclass

from langgraph.config import get_config

from core.logging import Logger, setup_logger
from core.types import RunId, TenantId
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.graph.errors import NotInSegment
from modules.graph.services.segment_bound import current_binding

# The exit code of a child process that stopped at a listed fault point. It is a fixed fact
# of the code, so the worker can tell an injected crash from any other.
FAULT_EXIT_CODE = 70

logger = setup_logger(__name__)


@dataclass(frozen=True, slots=True)
class RunContext:
    """The run a node belongs to, the node's name and attempt, and a logger that names them."""

    run_id: RunId
    tenant_id: TenantId
    workflow: str
    node: str
    attempt: int
    logger: Logger
    _binding: SegmentBinding

    @property
    def idempotency_key(self) -> str:
        """Return `"{run_id}:{node}"`, the same on every attempt, for a side effect to carry."""
        return f"{self.run_id}:{self.node}"

    def fault_point(self, name: str) -> None:
        """End the process here when `FAULTS` lists this point for this attempt (spec 22)."""
        fault = f"{self.workflow}.{self.node}:{name}@{self.attempt}"
        if fault in self._binding.faults:
            self.logger.warning("fault_point", fault=fault)
            self._binding.exit(FAULT_EXIT_CODE)


def run_context() -> RunContext:
    """Return the context of the node that is running; raise `NotInSegment` outside one."""
    binding = current_binding()
    node = _node_name()
    attempt = binding.node_attempts.get(node, 0) + 1
    return RunContext(
        run_id=binding.run_id,
        tenant_id=binding.tenant_id,
        workflow=binding.workflow,
        node=node,
        attempt=attempt,
        logger=logger.bind(
            run_id=str(binding.run_id),
            tenant_id=binding.tenant_id,
            workflow=binding.workflow,
            node=node,
            attempt=attempt,
        ),
        _binding=binding,
    )


def _node_name() -> str:
    """Read the running node's name from LangGraph's checkpoint namespace.

    The namespace is `node:<id>` in a node and `node:<id>|task:<id>` in a task it calls, so
    its first part names the node in both (pinned by the contract tests).
    """
    outside = "a segment is bound, but the helper was called outside a node of its graph"
    try:
        config = get_config()
    except RuntimeError as exc:
        raise NotInSegment(outside) from exc
    namespace: object = config.get("configurable", {}).get("checkpoint_ns")
    if not isinstance(namespace, str) or not namespace:
        raise NotInSegment(outside)
    return namespace.split("|")[0].split(":")[0]
