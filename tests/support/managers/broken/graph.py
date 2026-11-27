"""A manager whose graph module fails to import, so discovery can show it reports the failure.

It registers a workflow before failing, as a half-imported module can, so importing it again
would fail differently; discovery must keep reporting the first error.
"""

from modules.workflows import workflow


@workflow("broken", version=1)
def build() -> object:
    """Never used: the module fails before anything could call it."""
    return None


message = "this manager is broken on purpose"
raise RuntimeError(message)
