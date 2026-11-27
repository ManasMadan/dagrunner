# The one image every service runs; each service gives it a different command.
# The first stage installs the locked dependencies into /app/.venv, the second copies that
# environment and the source and runs as a user that is not root.
FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.14-slim AS build
COPY --from=uv /uv /usr/local/bin/
WORKDIR /app
# Copy rather than hard-link out of uv's cache, and compile once here, so the final stage
# starts fast and needs neither uv nor its cache.
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim
WORKDIR /app
RUN useradd --create-home --uid 10001 dagrunner \
    && mkdir /data \
    && chown dagrunner:dagrunner /data
COPY --from=build /app/.venv /app/.venv
COPY . .
# The virtual environment comes first on PATH, so `python` is its interpreter.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER 10001
CMD ["python", "-m", "apps.api.main", "--host", "0.0.0.0"]
