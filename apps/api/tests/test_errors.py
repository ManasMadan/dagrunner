"""Every error leaves the API as an RFC 9457 problem document, and never as a stack trace."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.api.app import document_app
from core.errors import BaseError

PROBLEM = "application/problem+json"


def app_raising(error: Exception) -> FastAPI:
    """The API with one more route, `/boom`, that raises `error`."""
    app = document_app()

    def boom() -> None:
        """Raise the error the test chose."""
        raise error

    app.add_api_route("/boom", boom)
    return app


def test_an_unknown_path_is_a_404_problem() -> None:
    """Routing errors are problem documents too."""
    response = TestClient(document_app()).get("/nowhere")
    assert response.headers["content-type"] == PROBLEM
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
    }


def test_a_wrong_method_is_a_405_problem() -> None:
    """A method the path does not take says so as a problem."""
    response = TestClient(document_app()).delete("/runs")
    assert (response.status_code, response.headers["content-type"]) == (405, PROBLEM)
    assert response.headers["Allow"] == "GET, POST"


def test_a_body_that_is_not_json_is_a_400_problem() -> None:
    """Bytes that do not parse as JSON never reach validation."""
    client = TestClient(document_app())
    response = client.post("/runs", content=b"\xff", headers={"Content-Type": "application/json"})
    assert (response.status_code, response.headers["content-type"]) == (400, PROBLEM)


def test_an_unexpected_base_error_is_a_500_problem_without_its_details() -> None:
    """An error no status is mapped for is a 500 that names no internals."""
    error = BaseError("secret internals", traceback="Traceback (most recent call last): ...")
    response = TestClient(app_raising(error)).get("/boom")
    assert (response.status_code, response.headers["content-type"]) == (500, PROBLEM)
    assert response.json()["type"] == "internal_error"
    assert "secret" not in response.text
    assert "Traceback" not in response.text


def test_any_other_exception_is_a_500_problem_too() -> None:
    """Even an error from outside dagrunner leaves as a problem, not a stack trace."""
    client = TestClient(app_raising(RuntimeError("secret")), raise_server_exceptions=False)
    response = client.get("/boom")
    assert (response.status_code, response.headers["content-type"]) == (500, PROBLEM)
    assert response.json()["type"] == "internal_error"
    assert "secret" not in response.text


def test_the_document_app_serves_no_operation() -> None:
    """The app the OpenAPI document is exported from has no platform to run anything on."""
    response = TestClient(document_app()).get("/dead-letters")
    assert (response.status_code, response.json()["type"]) == (500, "internal_error")
