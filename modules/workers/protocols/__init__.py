"""The interfaces the worker loop talks to its collaborators through."""

from modules.workers.protocols.child_launcher_protocol import ChildLauncher
from modules.workers.protocols.child_process_protocol import ChildProcess
from modules.workers.protocols.claim_operation_protocol import ClaimOperation
from modules.workers.protocols.complete_operation_protocol import CompleteOperation
from modules.workers.protocols.heartbeat_operation_protocol import HeartbeatOperation

__all__ = [
    "ChildLauncher",
    "ChildProcess",
    "ClaimOperation",
    "CompleteOperation",
    "HeartbeatOperation",
]
