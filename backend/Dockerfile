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
FROM python:3.12-slim AS builder

# uv is shipped as a static binary; install it from the official image
# rather than from PyPI so we get the most recent release.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Build args let CI pin Python + uv versions without editing the file.
ARG PYTHON_VERSION=3.12
ARG UV_VERSION=0.5

WORKDIR /app

# Copy only the manifest first so dependency resolution is cached
# separately from source code edits. `uv sync` compiles a fully
# pinned venv into .venv.
COPY requirements.txt ./
RUN uv venv --python ${PYTHON_VERSION} /app/.venv && \
    uv pip install --python /app/.venv/bin/python -r requirements.txt


# ─── Stage 2: runtime ────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

# Run as a non-root user. The app reads /app and writes nothing outside
# /data; the container orchestrator can mount a volume there for
# /data if it needs to persist runtime state (sqlite backups, etc.).
RUN groupadd --system --gid 1001 autopost && \
    useradd  --system --uid 1001 --gid 1001 --no-create-home --shell /sbin/nologin autopost

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    VIRTUAL_ENV=/app/.venv

WORKDIR /app

# Copy the built venv (no source needed at build time — orchestrator
# mounts the source separately or this Dockerfile is paired with a CI
# step that copies it in).
COPY --from=builder /app/.venv /app/.venv

# Default to the dev entrypoint; production deployments should override
# with a uvicorn command or a separate Dockerfile.
COPY backend ./backend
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

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
