"""Export OpenAPI schema + generate human-readable API reference.

Replicates tests/conftest.py: set a throwaway sqlite DATABASE_URL BEFORE
importing backend.main so the import never touches network/DB.

Usage:
    .\\venv\\Scripts\\python.exe scripts\\export_openapi.py

Outputs:
    docs/openapi.json  — app.openapi() dump (indent=2)
    docs/API.md        — human reference generated from the same live app
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# --- MUST run before any backend import -------------------------------------
_TMP_DIR = tempfile.mkdtemp(prefix="autopost_openapi_")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP_DIR}/openapi.db"
os.environ.setdefault("ENV", "development")
os.environ.setdefault("TENANT_MODE", "single")
os.environ.pop("JWT_SECRET", None)  # documented development open mode

from backend.main import app  # noqa: E402


def _auth_label(route) -> str:
    """Derive the real permission requirement from the route's dependency tree.

    - No user dependency            -> "public"
    - get_current_user_from_token   -> "any authenticated role"
    - require_role(...) guard       -> the captured role tuple
    """
    manual_labels = {
        "/api/v1/auth/logout": "any authenticated role",
        "/api/v1/auth/revoke": "any authenticated role",
        "/api/v1/auth/rotate": "role: approver",
    }
    manual_label = manual_labels.get(getattr(route, "path", ""))
    if manual_label:
        return manual_label

    roles: list[tuple] = []
    has_user_dep = False

    def walk(dep) -> None:
        nonlocal has_user_dep
        call = dep.call
        name = getattr(call, "__name__", "")
        qualname = getattr(call, "__qualname__", "")
        if name == "get_current_user_from_token":
            has_user_dep = True
        elif name == "_guard" and "require_role" in qualname:
            has_user_dep = True
            for cell in call.__closure__ or ():
                val = cell.cell_contents
                if isinstance(val, tuple):
                    roles.append(val)
        for sub in dep.dependencies:
            walk(sub)

    walk(route.dependant)
    if not has_user_dep:
        return "public"
    if not roles:
        return "any authenticated role"
    flat = sorted({r for tup in roles for r in tup})
    return "role: " + "|".join(flat)


def _body_schema_name(spec: dict, op: dict) -> str:
    ref = (
        op.get("requestBody", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema", {})
        .get("$ref", "")
    )
    return ref.rsplit("/", 1)[-1] if ref else "—"


def _response_info(op: dict) -> tuple[str, str]:
    """(comma-joined status codes, primary response schema name)."""
    codes = sorted(op.get("responses", {}).keys())
    primary_schema = "—"
    for code in codes:
        ref = (
            op["responses"][code]
            .get("content", {})
            .get("application/json", {})
            .get("schema", {})
            .get("$ref", "")
        )
        if ref:
            primary_schema = ref.rsplit("/", 1)[-1]
            break
    return ", ".join(codes), primary_schema


ROUTER_ORDER = [
    ("System", "/healthz"),
    ("System", "/api/v1/auth/token"),
    ("Content Engine", "/api/v1/content/"),
    ("Social Posts", "/api/v1/social/"),
    ("Reels Queue", "/api/v1/reels"),
]

METHOD_ORDER = ["get", "post", "patch", "put", "delete"]


def generate_api_md(spec: dict) -> str:
    lines: list[str] = []
    lines.append("# Auto-Post API Reference")
    lines.append("")
    lines.append(
        f"> Generated from `docs/openapi.json` (FastAPI `app.openapi()`) on "
        f"{datetime.now(timezone.utc).date().isoformat()} by "
        "`scripts/export_openapi.py`. Do not edit by hand — regenerate instead."
    )
    lines.append("")
    lines.append(f"- **Title:** {spec['info']['title']}  ")
    lines.append(f"- **Version:** {spec['info']['version']}  ")
    lines.append(f"- **Paths:** {len(spec['paths'])}")
    lines.append("")
    lines.append("## Authentication")
    lines.append("")
    lines.append("JWT Bearer tokens use `Authorization: Bearer <token>` and carry one of the verified roles `viewer`, `editor`, or `approver`.")
    lines.append("")
    lines.append("| Mode | Condition | Behavior |")
    lines.append("|---|---|---|")
    lines.append("| **Open (dev only)** | `ENV=development`, `TENANT_MODE=single`, and `JWT_SECRET` empty | Every request acts as `approver` (`dev@local`). Loud warning at boot. |")
    lines.append("| **Strict** | Valid raw `JWT_SECRET` or `JWT_SECRET_FILE` | Bearer JWT required; verified role and tenant claims apply. |")
    lines.append("| **Refused** | Non-development, multi-tenant, or invalid non-empty secret configuration | Startup and token decoding fail closed. |")
    lines.append("")
    lines.append("JWT secrets must be at least 32 UTF-8 bytes and printable ASCII only. Whitespace, controls, format characters, commas, separator/confusable material, and ambiguous segments are rejected; file-backed content is never trimmed.")
    lines.append("")
    lines.append("`TENANT_MODE=single` preserves the documented NULL-tenant compatibility namespace. `TENANT_MODE=multi` requires a verified tenant claim for every scoped read, insert, queue task, and AI cost guard. `ENABLE_TENANT_SCOPING` is deprecated development compatibility input and cannot replace explicit staging/production mode; multi-tenant system maintenance additionally requires `DEFAULT_TENANT_ID`.")
    lines.append("")
    lines.append("Only routes with no authentication dependency are labeled **public**. The keyword collection and detail reads require an authenticated viewer, editor, or approver and remain tenant-scoped.")
    lines.append("")
    lines.append("## Conventions")
    lines.append("")
    lines.append("- Base URL: `/api/v1` (except `/healthz`).")
    lines.append("- Status flow: `pending → processing → draft → review → approved → published`; `archived` / `failed` terminal.")
    lines.append("- Publish/schedule reject anything not `approved` (409).")
    lines.append("- Uniform errors across guarded routes: `401` missing/invalid Bearer, `403` wrong role, `404` unknown id, `409` invalid status transition, `422` validation failure.")
    lines.append("- Broker-down dispatch degrades gracefully: async triggers return `202` with `{\"status\": \"queued_stored\", \"dispatched\": false}` instead of failing.")
    lines.append("- Naive ISO datetimes (no timezone) are interpreted as UTC.")
    lines.append("")

    # Group paths by router prefix
    groups: dict[str, list[tuple[str, dict]]] = {}
    for path, item in spec["paths"].items():
        if path.startswith("/api/v1/content"):
            key = "Content Engine"
        elif path.startswith("/api/v1/social"):
            key = "Social Posts"
        elif path.startswith("/api/v1/reels"):
            key = "Reels Queue"
        else:
            key = "System"
        groups.setdefault(key, []).append((path, item))

    route_lookup = {}
    for r in app.routes:
        if hasattr(r, "methods") and hasattr(r, "dependant"):
            route_lookup[f"{sorted(r.methods)[0].casefold()} {r.path}"] = r
            continue
        # Newer Starlette keeps include_router() routes nested (_IncludedRouter);
        # effective_candidates() yields fully-prefixed contexts with .path/.methods/.dependant.
        eff = getattr(r, "effective_candidates", None)
        for c in (eff() if callable(eff) else None) or []:
            methods = getattr(c, "methods", None)
            if methods and getattr(c, "dependant", None) is not None:
                route_lookup[f"{sorted(methods)[0].casefold()} {c.path}"] = c

    for group in ["System", "Content Engine", "Social Posts", "Reels Queue"]:
        entries = groups.get(group, [])
        entries.sort(key=lambda e: e[0])
        lines.append(f"## {group}")
        lines.append("")
        lines.append("| Method | Path | Auth | Request body | Success codes | Response schema |")
        lines.append("|---|---|---|---|---|---|")
        for path, item in entries:
            for method in METHOD_ORDER:
                op = item.get(method)
                if not op:
                    continue
                route = route_lookup.get(f"{method.casefold()} {path}")
                auth = _auth_label(route) if route else "?"
                body = _body_schema_name(spec, op)
                codes, schema = _response_info(op)
                lines.append(
                    f"| `{method.upper()}` | `{path}` | {auth} | `{body}` | {codes} | `{schema}` |"
                )
        lines.append("")

    lines.append("## Component Schemas")
    lines.append("")
    schemas = sorted(spec.get("components", {}).get("schemas", {}).keys())
    lines.append(", ".join(f"`{s}`" for s in schemas))
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    spec = app.openapi()

    docs_dir = ROOT / "docs"
    docs_dir.mkdir(exist_ok=True)

    openapi_path = docs_dir / "openapi.json"
    openapi_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    api_md_path = docs_dir / "API.md"
    api_md_path.write_text(generate_api_md(spec), encoding="utf-8")

    print(f"wrote {openapi_path.relative_to(ROOT)} ({len(spec['paths'])} paths)")
    print(f"wrote {api_md_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
