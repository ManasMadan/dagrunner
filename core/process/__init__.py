"""What a long-running process needs to stop cleanly and to show it is alive."""

from core.process.health_file import HealthFile
from core.process.shutdown_flag import ShutdownFlag
from core.process.sigterm_handler import install_sigterm_handler
from core.process.stall_watchdog import StallWatchdog

__all__ = ["HealthFile", "ShutdownFlag", "StallWatchdog", "install_sigterm_handler"]
