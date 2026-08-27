"""ML infrastructure models: embedding cache + prompt versions.

Registered for startup create_all via backend/main.py _STARTUP_TABLES and for
autogenerate via alembic/env.py. Embedding column reuses VECTOR_1536_SAFE
(JSON on sqlite dev, vector(1536) on Postgres) — same convention as
ContentArticle.embedding.
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.models.content_engine import VECTOR_1536_SAFE


class EmbeddingCache(Base):
    """Cached OpenAI embeddings keyed by sha256(model|dims|text).

    One row per unique embedded text; embed_text() checks this table BEFORE
    calling the API and stores successful responses (best-effort — cache
    errors never block generation).
    """

    __tablename__ = "embedding_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str | None] = mapped_column(String(64), index=True)
    text_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    model: Mapped[str | None] = mapped_column(String(64))
    dims: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR_1536_SAFE)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PromptVersion(Base):
    """Versioned prompt templates per task (article_outline_user, ...).

    Generation reads the newest version per task_name and falls back to the
    hardcoded v1 constants in content_engine_service when this table is empty.
    """

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("task_name", "version", name="uq_prompt_task_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
