# The development container: Python 3.14 on Debian with git and make (the devcontainers
# Python image), plus the uv the rest of the repo uses. Docker comes from the
# docker-in-docker feature in devcontainer.json, so the Compose stack runs inside it.
FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM mcr.microsoft.com/devcontainers/python:3.3.4-3.14-trixie
COPY --from=uv /uv /uvx /usr/local/bin/
# The workspace is a bind mount, so uv copies files into .venv instead of hard-linking
# them from its cache on another filesystem.
ENV UV_LINK_MODE=copy
# No USER line: the image's own metadata makes VS Code connect as its `vscode` user.
