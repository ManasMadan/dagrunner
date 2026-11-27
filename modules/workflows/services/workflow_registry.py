"""The registry of graph-building functions, keyed by workflow name and version.

A builder is stored as `Callable[[], object]`, so this module never imports LangGraph; only
`modules/graph/services/shape_of.py` and the segment runner look inside what a builder returns.
`workflow`, `get_builder`, `discover_workflows` and the registry itself stay in one file because
they share the one module-level dict.
"""

import importlib
import pkgutil
from collections.abc import Callable

from core.logging import setup_logger
from modules.workflows.dto.discovery_error_dto import DiscoveryError
from modules.workflows.errors import WorkflowAlreadyRegistered, WorkflowVersionNotAvailable

type Builder = Callable[[], object]

logger = setup_logger(__name__)

_BUILDERS: dict[tuple[str, int], Builder] = {}
# A module that failed may have registered some workflows before it failed, so importing it
# again would fail differently. I keep the first error and report that on every pass.
_FAILED: dict[str, DiscoveryError] = {}


def workflow(name: str, *, version: int) -> Callable[[Builder], Builder]:
    """Register the decorated function as the builder of `name` at `version`."""

    def register(build: Builder) -> Builder:
        """Store `build` under the name and version, refusing a second claim on them."""
        key = (name, version)
        if key in _BUILDERS:
            raise WorkflowAlreadyRegistered(name, version)
        _BUILDERS[key] = build
        return build

    return register


def get_builder(name: str, version: int) -> Builder:
    """Return the builder of `name` at `version`, or raise `WorkflowVersionNotAvailable`."""
    try:
        return _BUILDERS[name, version]
    except KeyError:
        raise WorkflowVersionNotAvailable(name, version) from None


def discover_workflows(package: str) -> list[DiscoveryError]:
    """Import the `graph` module of every sub-package of `package`, so each registers itself.

    A module that fails to import is reported rather than raised, so one broken manager cannot
    hide the others. Importing is idempotent: a module imported before is not run again, and a
    module that failed is not retried; its first error is reported again.
    """
    root = importlib.import_module(package)
    managers = [info.name for info in pkgutil.iter_modules(root.__path__) if info.ispkg]
    errors: list[DiscoveryError] = []
    for manager in sorted(managers):
        module = f"{package}.{manager}.graph"
        if module in _FAILED:
            errors.append(_FAILED[module])
            continue
        try:
            importlib.import_module(module)
        except Exception as exc:
            logger.exception("workflow_import_failed", module=module)
            _FAILED[module] = DiscoveryError(module, f"{type(exc).__name__}: {exc}")
            errors.append(_FAILED[module])
    return errors
