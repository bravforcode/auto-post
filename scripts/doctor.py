"""Non-mutating production-readiness checks for Auto-Post.

The doctor reports configuration presence, safe transport metadata, required
files, and the Alembic graph. It never prints a secret, a DSN, a token, or a
provider response body. Network probes are opt-in with ``--probe-worker``.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FILES = (
    "backend/main.py",
    "backend/video_analysis/policy.py",
    "backend/video_analysis/runtime_probe.py",
    "alembic/versions/0018_video_analysis_tenant_idempotency.py",
    "frontend/package.json",
    ".env.example",
)


def _settings() -> Any:
    from backend.app.config import Settings

    # A doctor invocation is a fresh, read-only inspection. Constructing a
    # settings object here avoids a stale process-global facade after an
    # operator changes environment variables between checks.
    return Settings()


async def check_worker_readiness() -> dict[str, Any]:
    """Late-bound worker probe kept injectable for tests."""
    from backend.video_analysis.runtime_probe import check_worker_readiness as _probe

    return await _probe()


def _safe_transport(settings: Any) -> tuple[bool, str | None, list[str]]:
    from backend.video_analysis.policy import validate_worker_transport

    from backend.app.config import normalize_environment

    environment = normalize_environment(
        getattr(settings, "env", "development") or "development"
    )
    worker_url = str(getattr(settings, "video_analysis_worker_url", "") or "").strip()
    worker_token = str(getattr(settings, "video_analysis_worker_token", "") or "").strip()
    if not worker_url:
        production = environment in {"production", "staging"}
        return not production, None, ["worker_not_configured"] if production else []
    try:
        validate_worker_transport(
            environment=environment,
            worker_url=worker_url,
            worker_token=worker_token,
        )
    except ValueError as exc:
        message = str(exc).lower()
        if "https" in message:
            code = "worker_requires_https"
        elif "token" in message:
            code = "worker_token_missing"
        else:
            code = "worker_url_invalid"
        return False, worker_url.split(":", 1)[0].lower(), [code]
    return True, worker_url.split(":", 1)[0].lower(), []


def _migration_check() -> dict[str, Any]:
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        config = Config(str(ROOT / "alembic.ini"))
        heads = list(ScriptDirectory.from_config(config).get_heads())
    except Exception as exc:  # keep the report safe even if tooling is absent
        return {
            "ok": False,
            "head_count": 0,
            "heads": [],
            "issues": [f"migration_graph_{type(exc).__name__}"],
        }
    return {
        "ok": len(heads) == 1,
        "head_count": len(heads),
        "heads": heads,
        "issues": [] if len(heads) == 1 else ["migration_graph_must_have_one_head"],
    }


def collect_report(*, probe_worker: bool = False) -> dict[str, Any]:
    """Build a safe report without mutating the database or filesystem."""
    checks: dict[str, Any] = {}
    checks["files"] = {
        "ok": all((ROOT / path).is_file() for path in REQUIRED_FILES),
        "missing": [path for path in REQUIRED_FILES if not (ROOT / path).is_file()],
    }
    checks["migrations"] = _migration_check()

    try:
        settings = _settings()
    except Exception as exc:
        checks["settings"] = {
            "ok": False,
            "environment": None,
            "issues": [f"settings_invalid_{type(exc).__name__}"],
        }
        checks["auth"] = {"ok": False, "jwt_configured": False, "cors_configured": False}
        checks["database"] = {"ok": False, "configured": False}
        checks["worker"] = {"ok": False, "configured": False, "issues": ["settings_invalid"]}
        return {
            "schema_version": "1",
            "ready": False,
            "checks": checks,
        }

    from backend.app.auth import validate_security_startup
    from backend.app.config import normalize_environment

    environment = normalize_environment(
        getattr(settings, "env", "development") or "development"
    )
    production = environment in {"production", "staging"}
    raw_jwt_secret = getattr(settings, "jwt_secret", "") or ""
    jwt_configured = bool(raw_jwt_secret)
    cors = str(getattr(settings, "cors_origins", "") or "").strip()
    cors_configured = bool(cors and cors != "*")
    security_issues: list[str] = []
    try:
        validate_security_startup(settings)
    except Exception as exc:  # keep operator output stable and secret-free
        message = str(exc).lower()
        if "tenant_mode" in message:
            security_issues.append("tenant_mode_required")
        elif "default_tenant_id" in message:
            security_issues.append("default_tenant_id_missing")
        elif "jwt_secret" in message or "jwt secret" in message:
            security_issues.append(
                "jwt_secret_invalid" if raw_jwt_secret else "jwt_secret_missing"
            )
        else:
            security_issues.append("security_configuration_invalid")
    database_configured = bool(
        str(getattr(settings, "database_url", "") or "").strip()
        or str(getattr(settings, "database_url_file", "") or "").strip()
    )
    checks["settings"] = {"ok": True, "environment": environment, "issues": []}
    checks["auth"] = {
        "ok": not security_issues and jwt_configured and (not production or cors_configured),
        "jwt_configured": jwt_configured,
        "cors_configured": cors_configured,
        "issues": (
            (["jwt_secret_missing"] if production and not jwt_configured and "jwt_secret_missing" not in security_issues else [])
            + (["cors_not_explicit"] if production and not cors_configured else [])
            + security_issues
        ),
    }
    checks["database"] = {
        "ok": database_configured or not production,
        "configured": database_configured,
        "issues": ["database_not_configured"] if production and not database_configured else [],
    }
    worker_ok, transport, worker_issues = _safe_transport(settings)
    checks["worker"] = {
        "ok": worker_ok,
        "configured": bool(getattr(settings, "video_analysis_worker_url", "")),
        "token_configured": bool(getattr(settings, "video_analysis_worker_token", "")),
        "transport": transport,
        "issues": worker_issues,
    }
    webhook_map = getattr(settings, "SITE_REBUILD_WEBHOOK_MAP", {}) or {}
    webhook_secret = bool(str(getattr(settings, "site_rebuild_webhook_secret", "") or "").strip())
    checks["webhooks"] = {
        "ok": not production or not webhook_map or webhook_secret,
        "configured": bool(webhook_map),
        "secret_configured": webhook_secret,
        "issues": ["webhook_secret_missing"] if production and webhook_map and not webhook_secret else [],
    }

    from backend.video_analysis.runtime_probe import get_runtime_probe

    runtime = get_runtime_probe()
    checks["runtime"] = {
        "ok": bool(runtime.get("ready")),
        "config_drift": runtime.get("config_drift", []),
        "budget_scope": runtime.get("budget_scope"),
        "budgets": runtime.get("budgets", {}),
    }

    if probe_worker:
        probe = asyncio.run(check_worker_readiness())
        checks["worker_probe"] = {
            "ok": probe.get("status") in {"ok", "skipped"},
            "status": probe.get("status"),
            "code": probe.get("code"),
        }

    required_checks = [checks["files"], checks["migrations"], checks["settings"], checks["auth"], checks["database"], checks["worker"], checks["webhooks"], checks["runtime"]]
    if probe_worker:
        required_checks.append(checks["worker_probe"])
    return {
        "schema_version": "1",
        "ready": all(bool(item.get("ok")) for item in required_checks),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument(
        "--safe",
        action="store_true",
        help="run without network probes (the default; mutually exclusive with --probe-worker)",
    )
    parser.add_argument("--probe-worker", action="store_true", help="perform a bounded /healthz probe")
    args = parser.parse_args(argv)
    if args.safe and args.probe_worker:
        parser.error("--safe cannot be combined with --probe-worker")
    report = collect_report(probe_worker=args.probe_worker)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        print(f"doctor ready={str(report['ready']).lower()}")
        for name, check in report["checks"].items():
            print(f"{name}: {'ok' if check.get('ok') else 'fail'}")
            for issue in check.get("issues", []) or check.get("config_drift", []):
                print(f"  - {issue}")
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
