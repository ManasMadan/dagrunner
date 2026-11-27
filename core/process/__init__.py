"""What a long-running process needs to stop cleanly and to show it is alive."""

from core.process.health_file import HealthFile
from core.process.shutdown_flag import ShutdownFlag
from core.process.sigterm_handler import install_sigterm_handler

__all__ = ["HealthFile", "ShutdownFlag", "install_sigterm_handler"]
