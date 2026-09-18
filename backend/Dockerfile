# syntax=docker/dockerfile:1.7
# Multi-stage build for the FastAPI backend.
# Stage 1: build wheels in a "builder" image with full toolchain.
# Stage 2: copy site-packages + the app into a slim runtime image.
#
# Why multi-stage: keeps the final image small (no gcc, no build-essential)
# and reduces attack surface (fewer binaries in the runtime layer).
# uv is used because it resolves the lock-stepped dependency tree in
# 1-2 seconds, vs pip's 20-30s for a project this size.

# ─── Stage 1: build deps ───────────────────────────────────────────────────
FROM python:3.12-alpine@sha256:c4634f578a412db396771b61b064c6e546c9d6414c7fb5b1b05d5871f1885f7b AS builder

# uv is shipped as a static binary; install it from the official image
# rather than from PyPI so we get the most recent release.
COPY --from=ghcr.io/astral-sh/uv:0.11.8@sha256:3b7b60a81d3c57ef471703e5c83fd4aaa33abcd403596fb22ab07db85ae91347 /uv /usr/local/bin/uv

# Build arg lets CI pin the Python version without editing the file.
ARG PYTHON_VERSION=3.12

WORKDIR /app

# Copy only the manifest first so dependency resolution is cached
# separately from source code edits. `uv sync` compiles a fully
# pinned venv into .venv.
COPY requirements.txt ./
RUN uv venv --python ${PYTHON_VERSION} /app/.venv && \
    uv pip install --python /app/.venv/bin/python -r requirements.txt


# ─── Stage 2: runtime ────────────────────────────────────────────────────
FROM python:3.12-alpine@sha256:c4634f578a412db396771b61b064c6e546c9d6414c7fb5b1b05d5871f1885f7b AS runtime

# Run as non-root. Production schema ownership belongs to the one-shot
# Alembic service in docker-compose.prod.yml, never to this image entrypoint.
RUN apk upgrade --no-cache
RUN addgroup -S -g 1001 autopost && \
    adduser -S -D -H -u 1001 -G autopost autopost

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    VIRTUAL_ENV=/app/.venv

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

# Copy every runtime module used by the API, worker, and dedicated scheduler.
COPY backend ./backend
COPY automation ./automation
COPY alembic ./alembic
COPY alembic.ini ./
COPY scripts ./scripts

USER autopost

EXPOSE 8000

# Healthcheck: hit /healthz so the orchestrator can detect a stuck
# process. The endpoint is in-memory — no DB dependency, so the
# container is considered healthy as long as uvicorn is accepting TCP.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; \
        sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status==200 else 1)"

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
