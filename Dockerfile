# auto-post Dockerfile
# Multi-stage: builder installs dependencies, runtime copies only what's needed.
# Targets Fly.io / Render / generic Linux container with SQLite (no Postgres).
#
# Build:   docker build -t auto-post:latest .
# Run:     docker run -p 8000:8000 -e DATABASE_URL=sqlite+aiosqlite:///./auto_post.db auto-post:latest

# -------- builder stage --------
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Install build deps for any wheels that need compiling
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --prefix=/install -r requirements.txt

# -------- runtime stage --------
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    ENV=production

# Run as non-root
RUN useradd --create-home --uid 1000 app
WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY --chown=app:app backend/ /app/backend/
COPY --chown=app:app automation/ /app/automation/
COPY --chown=app:app scripts/ /app/scripts/
COPY --chown=app:app tools/ /app/tools/
COPY --chown=app:app alembic/ /app/alembic/
COPY --chown=app:app alembic.ini /app/alembic.ini
COPY --chown=app:app requirements.txt /app/requirements.txt

USER app

# Init schema on container start (idempotent). Then run uvicorn.
# NOTE: SQLite path uses in-container file. For multi-replica deploy
# swap DATABASE_URL to Postgres and run alembic upgrade head.
CMD ["sh", "-c", "python scripts/init_schema_sqlite.py && uvicorn backend.main:app --host 0.0.0.0 --port $PORT"]
