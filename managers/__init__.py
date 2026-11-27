"""The workflow managers: one sub-package per workflow, each with a `graph` module.

`discover_workflows` imports every sub-package's `graph`, which registers its builders, so a
new workflow is a new folder here and nothing else changes.
"""
