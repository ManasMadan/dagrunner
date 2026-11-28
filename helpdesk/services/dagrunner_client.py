"""dagrunner's run API, as the helpdesk calls it from the server."""

from typing import Literal

import httpx
from pydantic import TypeAdapter

from core.types import JsonObject
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.schemas.pause_answer import PauseAnswer
from helpdesk.schemas.run_accepted_answer import RunAcceptedAnswer
from helpdesk.schemas.run_state_answer import RunStateAnswer

WORKFLOW = "helpdesk"
# The demo has one tenant; the UI never shows another.
TENANT = "acme"
# The status of a decision on a run that was already decided.
CONFLICT = 409
_DETAIL = TypeAdapter[JsonObject](JsonObject)


class DagrunnerClient:
    """Submits, reads and decides runs over HTTP. The browser never calls dagrunner itself."""

    def __init__(self, http: httpx.Client) -> None:
        """Take a client already pointed at the API's base URL, with its timeout."""
        self._http = http

    def submit(self, ticket_id: str, ticket: JsonObject) -> str:
        """Start the `helpdesk` workflow for the ticket and return the run ID.

        The ticket ID is the idempotency key, so a submit repeated after a timeout gets the
        first run back instead of starting a second.
        """
        body: JsonObject = {"workflow": WORKFLOW, "tenant_id": TENANT, "input": {"ticket": ticket}}
        response = self._send("POST", "/runs", json=body, headers={"Idempotency-Key": ticket_id})
        return RunAcceptedAnswer.model_validate_json(response.content).run_id

    def run(self, run_id: str) -> RunSnapshot:
        """Read the run: its state, its pause's payload while it waits, read as a tool request
        or a reply proposal by its `kind`, and all of its detail."""
        response = self._send("GET", f"/runs/{run_id}")
        answer = RunStateAnswer.model_validate_json(response.content)
        detail = _DETAIL.validate_json(response.content)
        if answer.approval_request is None:
            return RunSnapshot(answer.state, None, detail)
        payload = answer.approval_request.payload
        pause = PauseAnswer.model_validate(payload).dto()
        return RunSnapshot(answer.state, payload, detail, pause)

    def decide(
        self,
        run_id: str,
        decision: Literal["approve", "reject"],
        decided_by: str,
        response: JsonObject | None,
        comment: str | None = None,
    ) -> None:
        """Approve the run with the response, or reject it, with an optional comment.

        A 409 means the run was already decided, by another admin, a second click or a
        customer's reply; the page that follows shows how, so there is nothing more to do.
        """
        body: JsonObject = {"decision": decision, "decided_by": decided_by}
        if response is not None:
            body["response"] = response
        if comment is not None:
            body["comment"] = comment
        self._send("POST", f"/runs/{run_id}/approval", json=body, conflict_ok=True)

    def replay(self, run_id: str) -> None:
        """Replay a failed run from its checkpoint. Any refusal raises `PlatformUnavailable`,
        so the ticket is only retried once the platform has accepted."""
        self._send("POST", f"/runs/{run_id}/replay")

    def _send(
        self,
        method: str,
        path: str,
        *,
        json: JsonObject | None = None,
        headers: dict[str, str] | None = None,
        conflict_ok: bool = False,
    ) -> httpx.Response:
        """Make one call; a failure to connect or an error status raises `PlatformUnavailable`."""
        try:
            response = self._http.request(method, path, json=json, headers=headers)
            if not (conflict_ok and response.status_code == CONFLICT):
                response.raise_for_status()
        except httpx.HTTPError as error:
            raise PlatformUnavailable(str(error)) from error
        return response
