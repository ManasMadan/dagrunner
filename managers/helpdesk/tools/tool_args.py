"""The base of every tool's arguments."""

from pydantic import BaseModel, ConfigDict


class ToolArgs(BaseModel):
    """What every tool takes: the reason, which the admin reads beside the buttons.

    Extra keys are refused, so a model that invents an argument has its call dropped.
    """

    model_config = ConfigDict(extra="forbid")

    reason: str
