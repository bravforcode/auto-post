"""Regression: frontend ROLE_PERMISSIONS must mirror backend ROLE_PERMISSIONS.

Both files declare the same role->permissions matrix. If a
backend permission is added but the frontend isn't updated, the
UI hides buttons the user can actually do. If a frontend
permission is added that the backend doesn't enforce, the user
sees a button that does nothing (RBAC bypass via UI).

This test reads both files and asserts the per-role permission
sets are identical. Per the existing
tests/test_rbac.test.tsx contract on the frontend, this is a
load-bearing test.
"""
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / "backend" / "app" / "auth.py"
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "src" / "roles.ts"


def _parse_backend(text: str) -> dict[str, set[str]]:
    """Parse the backend ROLE_PERMISSIONS dict from auth.py source.

    The shape is a multi-line dict literal with role-keyed sets.
    We extract role -> frozenset(perms) using a regex on the
    `ROLE_X: { ... }` lines.
    """
    out: dict[str, set[str]] = {}
    # ROLE_VIEWER: {"read"},
    # ROLE_EDITOR: {"read", "edit_draft", "create_keyword"},
    # ROLE_APPROVER: {"read", ..., "schedule"},
    pattern = re.compile(
        r'ROLE_(\w+):\s*\{([^}]*)\}', re.MULTILINE
    )
    for m in pattern.finditer(text):
        role = m.group(1).lower()
        perms = {p.strip().strip('"').strip("'") for p in m.group(2).split(",") if p.strip()}
        out[role] = perms
    return out


def _parse_frontend(text: str) -> dict[str, set[str]]:
    """Parse the frontend ROLE_PERMISSIONS from roles.ts."""
    out: dict[str, set[str]] = {}
    # viewer: new Set(['read']),
    # editor: new Set(['read', 'edit_draft', 'create_keyword']),
    # approver: new Set([...])
    pattern = re.compile(
        r"(\w+):\s*new Set\(\[([^\]]*)\]\)", re.MULTILINE
    )
    for m in pattern.finditer(text):
        role = m.group(1).lower()
        perms = {p.strip().strip("'").strip('"') for p in m.group(2).split(",") if p.strip()}
        out[role] = perms
    return out


def test_frontend_role_permissions_match_backend():
    """The two RBAC matrices must be byte-identical at the
    per-role permission-set level. A divergence here means either
    the UI hides actions the API permits, or shows actions the API
    refuses (RBAC bypass)."""
    backend_text = BACKEND.read_text(encoding="utf-8")
    frontend_text = FRONTEND.read_text(encoding="utf-8")

    backend = _parse_backend(backend_text)
    frontend = _parse_frontend(frontend_text)

    assert set(backend) == set(frontend), (
        f"role names differ: backend={set(backend)} frontend={set(frontend)}"
    )
    for role in backend:
        assert backend[role] == frontend[role], (
            f"permissions differ for role={role!r}:\n"
            f"  backend only: {backend[role] - frontend[role]}\n"
            f"  frontend only: {frontend[role] - backend[role]}"
        )
