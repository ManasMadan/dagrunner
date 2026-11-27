"""Read a YAML file into a pydantic model, at the boundary where settings enter the process."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from modules.workflows.errors import RegistrationError


def load_yaml_model[M: BaseModel](path: Path, model: type[M]) -> M:
    """Read a YAML file into `model`, raising `RegistrationError("invalid_file")` on any fault."""
    try:
        return model.model_validate(yaml.safe_load(path.read_text()))
    except (yaml.YAMLError, ValidationError) as exc:
        raise RegistrationError("invalid_file", f"{path}: {exc}") from exc
