# syntax=docker/dockerfile:1
#
# Filing Lens read-only MCP server (`fl mcp serve`, stdio by default).
# Runtime dependencies only: the `dev` and `tools` groups are not installed. No data, no
# secrets, no tests: the build context is an allowlist (see .dockerignore).
#
# The server reads the local database only (it refuses any other host on purpose), so run it
# with host networking: docker run --rm -i --network host -e FL_DATABASE_URL=... IMAGE

# python:3.12-slim and uv 0.13.8, both pinned by the digest of their multi-platform index.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_NO_CACHE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Third-party dependencies first: this layer changes only with uv.lock.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-default-groups --no-install-project
# The project itself, installed editable so that config/universes sits beside src/ as the
# code expects (filinglens.edgar.universe finds it relative to the source tree).
COPY src ./src
COPY config ./config
RUN uv sync --locked --no-default-groups \
    && python -m compileall -q -j 0 src

FROM ${PYTHON_IMAGE}
RUN groupadd --system --gid 10001 filinglens \
    && useradd --system --uid 10001 --gid filinglens --no-create-home --shell /usr/sbin/nologin \
        filinglens
COPY --from=build /app /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
USER filinglens:filinglens
ENTRYPOINT ["fl", "mcp", "serve"]
