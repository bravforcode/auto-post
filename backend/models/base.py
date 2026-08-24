"""Compat re-export — canonical Base lives in backend.app.database (spec §2.2)."""
from backend.app.database import Base

__all__ = ["Base"]
