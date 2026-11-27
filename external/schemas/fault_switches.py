"""The body of `POST /admin/faults`."""

from pydantic import BaseModel, ConfigDict, Field

from external.dto.faults_dto import Faults


class FaultSwitches(BaseModel):
    """A change to the fault switches; a switch left out keeps its value."""

    model_config = ConfigDict(extra="forbid")

    fail_next: int | None = Field(default=None, ge=0)
    status: int | None = Field(default=None, ge=400, le=599)
    delay_next: int | None = Field(default=None, ge=0)
    delay_s: float | None = Field(default=None, ge=0)
    dedupe: bool | None = None

    def over(self, faults: Faults) -> Faults:
        """Return `faults` with the switches this change gives."""
        return Faults(
            fail_next=faults.fail_next if self.fail_next is None else self.fail_next,
            status=faults.status if self.status is None else self.status,
            delay_next=faults.delay_next if self.delay_next is None else self.delay_next,
            delay_s=faults.delay_s if self.delay_s is None else self.delay_s,
            dedupe=faults.dedupe if self.dedupe is None else self.dedupe,
        )
