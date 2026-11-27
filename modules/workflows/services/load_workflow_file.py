"""Read one workflow settings file."""

from pathlib import Path

from modules.workflows.schemas.workflow_file import WorkflowFile
from modules.workflows.services.load_yaml_model import load_yaml_model


def load_workflow_file(path: Path) -> WorkflowFile:
    """Read and check one workflow settings file."""
    return load_yaml_model(path, WorkflowFile)
