"""The settings a workflow's chat model is built from."""

from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LlmSettings(BaseSettings):
    """Which chat model a manager builds: the mock, or a real provider's model.

    They are apart from `Settings` because a manager run on a developer's machine needs them
    and nothing else: no database or broker URL.
    """

    # Every settings class reads the same `.env`, so each one skips the others' keys.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_mode: Literal["mock", "real"] = "mock"
    llm_model: str = ""
    mock_llm_delay_s: float = Field(default=0.0, ge=0)

    @model_validator(mode="after")
    def _check_llm_model(self) -> Self:
        """Real mode has nothing to call without a model."""
        if self.llm_mode == "real" and not self.llm_model:
            raise ValueError("LLM_MODE=real needs LLM_MODEL, as provider:model")
        return self
