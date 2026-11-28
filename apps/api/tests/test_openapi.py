"""The committed OpenAPI document: current, with examples, and true about its errors."""

import runpy
import sys
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from core.errors.problem_schema import Problem
from scripts.export_openapi import main, render

REPO = Path(__file__).parents[3]
METHODS = frozenset({"get", "post", "put", "patch", "delete"})

type Json = dict[str, object]


DOCUMENT = TypeAdapter(dict[str, object])


def document() -> Json:
    """The document as the app describes itself now."""
    return DOCUMENT.validate_json(render())


def as_json(value: object) -> Json:
    """Narrow one part of the document to an object."""
    return DOCUMENT.validate_python(value)


def operations() -> list[tuple[str, Json]]:
    """Every operation in the document, named `METHOD path`."""
    found: list[tuple[str, Json]] = []
    for path, item in as_json(document()["paths"]).items():
        for method, operation in as_json(item).items():
            if method in METHODS:
                found.append((f"{method.upper()} {path}", as_json(operation)))
    return found


def resolve(schema: Json) -> Json:
    """Follow a `$ref` into the components, and an array into its items."""
    ref = schema.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        return resolve(as_json(as_json(as_json(document()["components"])["schemas"])[name]))
    if schema.get("type") == "array":
        return resolve(as_json(schema["items"]))
    return schema


def has_example(content: Json) -> bool:
    """Whether a media type, or the schema it points to, carries an example."""
    media = as_json(next(iter(content.values())))
    if "example" in media or "examples" in media:
        return True
    return "examples" in resolve(as_json(media.get("schema", {})))


def test_openapi_json_is_current() -> None:
    """The committed file equals what `make openapi` writes now."""
    assert (REPO / "openapi.json").read_text() == render()


@pytest.mark.parametrize("word", ["ticket", "triage", "severity", "video", "transcode"])
def test_the_document_knows_no_workflows_domain(word: str) -> None:
    """The API is the platform's, so its examples and descriptions name no sample workflow."""
    assert word not in render().lower()


def test_every_operation_documents_an_example() -> None:
    """`/docs` shows an example answer for every operation, and every request body has one."""
    for name, operation in operations():
        responses = as_json(operation["responses"])
        success = [as_json(r) for code, r in responses.items() if code.startswith("2")]
        assert success, name
        assert all(has_example(as_json(r["content"])) for r in success), name
        if "requestBody" in operation:
            assert has_example(as_json(as_json(operation["requestBody"])["content"])), name


def test_every_error_status_is_documented_as_a_problem() -> None:
    """Each error status an operation declares is the Problem shape in problem+json."""
    problem = DOCUMENT.validate_python(Problem.model_json_schema())
    for name, operation in operations():
        for code, response in as_json(operation["responses"]).items():
            if int(code) < 400:
                continue
            content = as_json(as_json(response)["content"])
            assert list(content) == ["application/problem+json"], (name, code)
            schema = as_json(as_json(content["application/problem+json"])["schema"])
            # The document leaves out `"default": null`; everything else is the Problem schema.
            assert (schema["title"], schema["required"]) == (problem["title"], problem["required"])
            assert as_json(schema["properties"]).keys() == as_json(problem["properties"]).keys()


def test_every_operation_with_input_declares_422_and_no_default_validation_shape() -> None:
    """FastAPI's own validation error shape is never documented, because it is never sent."""
    for name, operation in operations():
        if "parameters" in operation or "requestBody" in operation:
            assert "422" in as_json(operation["responses"]), name
    assert "HTTPValidationError" not in as_json(as_json(document()["components"])["schemas"])


def test_the_document_names_every_route_of_the_app() -> None:
    """Nothing the app serves is left out of the document."""
    names = {name for name, _ in operations()}
    assert names == {
        "POST /runs",
        "GET /runs",
        "GET /runs/{run_id}",
        "POST /runs/{run_id}/approval",
        "POST /runs/{run_id}/cancel",
        "POST /runs/{run_id}/replay",
        "GET /dead-letters",
        "GET /workflows",
        "GET /state-machines",
        "GET /healthz",
        "GET /readyz",
    }
    assert as_json(document()["info"])["title"] == "dagrunner"


def test_a_created_run_links_to_the_operations_on_it() -> None:
    """The 202 of a submit links `run_id` to every operation on one run.

    Clients, and the fuzz test's stateful phase, follow these links from a new run onwards.
    """
    paths = as_json(document()["paths"])
    ids = {
        as_json(operation).get("operationId")
        for item in paths.values()
        for method, operation in as_json(item).items()
        if method in METHODS
    }
    submit = as_json(as_json(as_json(paths["/runs"])["post"])["responses"])
    links = as_json(as_json(submit["202"])["links"])
    targets = {as_json(link)["operationId"] for link in links.values()}
    assert targets == {"get_run", "decide_approval", "cancel_run", "replay_run"}
    assert targets <= ids
    for link in links.values():
        assert as_json(as_json(link)["parameters"]) == {"run_id": "$response.body#/run_id"}


def test_main_writes_the_default_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no argument the document goes to `openapi.json` in the working folder."""
    monkeypatch.chdir(tmp_path)
    assert main([]) == 0
    assert (tmp_path / "openapi.json").read_text() == render()


def test_run_as_a_module_writes_the_file_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`python -m scripts.export_openapi PATH` writes to PATH."""
    out = tmp_path / "api.json"
    monkeypatch.setattr(sys, "argv", ["export_openapi", str(out)])
    # This file already imported the module; runpy wants to run a fresh copy as __main__.
    monkeypatch.delitem(sys.modules, "scripts.export_openapi")
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("scripts.export_openapi", run_name="__main__")
    assert exit_info.value.code == 0
    assert out.read_text() == render()
