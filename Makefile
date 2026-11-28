# Every command for working on this repo. Each one runs through uv, so nothing needs to
# be installed globally except uv, git and Docker.

# The shell scripts and Dockerfiles that exist so far; their linters skip what is absent.
SHELL_SCRIPTS := .githooks/pre-commit .githooks/commit-msg $(shell find scripts -name '*.sh' 2>/dev/null)
DOCKERFILES := $(wildcard docker/Dockerfile .devcontainer/Dockerfile)

# First-time setup, safe to run again.
setup:
	uv sync --locked
	@if [ -f .env.example ] && [ ! -f .env ]; then cp .env.example .env && echo "Created .env from .env.example"; fi
	git config core.hooksPath .githooks
	@if [ -f docker-compose.yml ]; then docker compose pull --ignore-buildable; fi

doctor:
	uv run python -m scripts.doctor

up:
	docker compose up --build --detach --wait

down:
	docker compose down

logs:
	docker compose logs --follow

ps:
	docker compose ps

format:
	uv run ruff format .
	uv run ruff check --fix .

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run deptry .
	uv run python -m scripts.check_suppressions
	uv run shellcheck $(SHELL_SCRIPTS)
	$(if $(DOCKERFILES),uv run hadolint $(DOCKERFILES))

check-types:
	uv run basedpyright

test:
	uv run pytest

test-integration:
	uv run pytest -m integration

coverage:
	uv run pytest -m "" --cov --cov-report=term-missing

state-docs:
	uv run python -m scripts.state_docs

openapi:
	uv run python -m scripts.export_openapi

test-fuzz:
	uv run pytest -m fuzz

test-e2e:
	uv run pytest -m e2e

# The scenario scripts of spec section 22, against the stack `make up` started. `make demo-3`
# runs scripts/demo/03_*.sh; `make demo-all` runs all twelve in order and stops at a failure.
demo-%:
	bash scripts/demo/$$(printf '%02d' $*)_*.sh

demo-all:
	@for script in scripts/demo/[0-9][0-9]_*.sh; do echo "### $$script"; bash "$$script" || exit 1; done

.PHONY: setup doctor up down logs ps format lint check-types test test-integration coverage state-docs openapi test-fuzz test-e2e demo-all
