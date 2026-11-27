format:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run deptry .

check-types:
	uv run basedpyright

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

coverage:
	uv run pytest -m "" --cov --cov-report=term-missing

.PHONY: format lint check-types test test-integration coverage
