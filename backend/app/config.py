"""
Standalone settings — spec §1: "รวม META_* + FACEBOOK_* ให้เป็น META_* เดียว".

Legacy consumers (backend/agents/social/*) read UPPERCASE attributes via
getattr(settings, "FACEBOOK_ACCESS_TOKEN", None) — the uppercase @property
bridge below feeds them from the unified META_*/LINE_* env fields WITHOUT
touching agent files (spec §6 does not list social agents as modified).
"""
import os
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_webhook_map(raw: str) -> dict[str, str]:
    """'site_a=https://x,site_b=https://y' -> {'site_a': 'https://x', ...}"""
    out: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            k, _, v = part.partition("=")
            out[k.strip()] = v.strip()
    return out


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- App ---
    env: str = "development"
    port: int = 8000
    dashboard_url: str = "https://bravos.ai"

    # --- Audit log retention ---
    # approval_audit_log is purged by a daily Celery beat task; the
    # retention window is in days. Default 90 matches common SOC2
    # guidance for non-financial approvals. Increase for compliance.
    audit_retention_days: int = 90

    # --- Multi-tenancy ---
    # When False (default), tenant_id is nullable everywhere and queries
    # don't scope — backwards-compatible with single-tenant deployments.
    # When True, every business row carries a non-null tenant_id and
    # queries filter on the JWT's tenant_id claim.
    enable_tenant_scoping: bool = False
    # The tenant the Celery worker / cron runs as. Set via env
    # DEFAULT_TENANT_ID per worker. When empty, tenant isolation
    # assumes the system is single-tenant (no row will be rejected
    # because sys_tid is None).
    default_tenant_id: str = ""

    # --- AI cost guard ---
    # Daily spend cap per worker (or per tenant in multi-tenant mode).
    # Set AI_DAILY_CAP_USD=5 (default) in dev. Production should set
    # this in the per-worker env.
    ai_daily_cap_usd: float = 5.0

    # --- OpenTelemetry tracing ---
    # Set OTEL_ENABLED=true in production to wire up the OTLP exporter.
    # Tests and dev leave it off so no network calls are made.
    otel_enabled: bool = False
    otel_service_name: str = "auto-post"

    # --- Meta (unified naming — automation/ + agents both use these) ---
    meta_page_token: str = ""
    meta_page_id: str = ""
    meta_access_token: str = ""
    meta_ad_account_id: str = ""
    ig_user_id: str = ""

    # --- LINE (no META equivalent — kept as-is) ---
    line_channel_id: str | None = None
    line_channel_secret: str | None = None
    line_channel_access_token: str | None = None
    line_admin_user_id: str | None = None
    line_agent_enabled: bool = False

    # --- TikTok Content Posting API (video only; text posts have no API) ---
    tiktok_access_token: str = ""
    tiktok_privacy_level: str = "SELF_ONLY"  # safe default; PUBLIC_TO_EVERYONE opt-in

    # --- YouTube Data API v3 (upload needs OAuth refresh token w/ youtube.upload scope) ---
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_refresh_token: str = ""
    youtube_privacy_status: str = "private"  # private | unlisted | public
    youtube_category_id: str = "22"  # People & Blogs

    # --- Auth (JWT) ---
    # Resolve order: env JWT_SECRET, then file at $JWT_SECRET_FILE
    # (Docker secrets / k8s projected volumes). The file-based path is
    # set by docker-compose.prod.yml so a single env var is enough to
    # wire it up — no shell pipe required.
    jwt_secret: str = ""  # empty + development => open mode (local dev only)
    jwt_algorithm: str = "HS256"

    @model_validator(mode="before")
    @classmethod
    def _load_jwt_secret_from_file(cls, data: Any) -> Any:
        """If JWT_SECRET is unset but JWT_SECRET_FILE points to a readable
        file, load the secret from the file. Used by the production
        compose overlay (secrets mount → /run/secrets/jwt_secret) and
        by k8s projected volumes that surface secrets as files.
        """
        if isinstance(data, dict):
            if not data.get("jwt_secret") and data.get("jwt_secret_file"):
                try:
                    with open(data["jwt_secret_file"], encoding="utf-8") as fh:
                        data["jwt_secret"] = fh.read().strip()
                except OSError:
                    # Caller wanted file-based secret but couldn't read
                    # it — leave jwt_secret empty; main.py's production
                    # boot guard will refuse to start the app.
                    pass
        return data

    jwt_secret_file: str = ""  # path to file containing jwt_secret
    access_token_expire_minutes: int = 60 * 12

    # --- Security: CORS + CSRF ---
    # Comma-separated origin list. Empty = "*" (dev only). Production MUST
    # set this to the front-end's exact origin(s) — wildcard + Bearer-token
    # is a documented CORS footgun (e.g. https://github.com/0xInfection/AWSomeX).
    cors_origins: str = "*"
    # CSRF: HMAC of (token + origin) sent as X-CSRF-Token header. Required
    # only for cookie-based sessions; Bearer-token clients pass Authorization
    # which already defeats CSRF. We still verify when CSRF is enabled.
    csrf_enabled: bool = False
    csrf_secret: str = ""

    # --- Infra ---
    database_url: str = ""
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # --- AI ---
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    # --- Publish webhooks: SITE_REBUILD_WEBHOOKS=site_a=https://...,site_b=... ---
    site_rebuild_webhooks: str = ""
    # Optional shared secret. When set, the rebuild webhook includes an
    # X-Rebuild-Signature: sha256=<hex> header so the receiver can reject
    # calls without the matching HMAC. Without a secret, the webhook is
    # signed by nothing — anyone who learns the URL can trigger a rebuild.
    site_rebuild_webhook_secret: str = ""

    # --- Stripe (funnel webhook receiver) ---
    # Empty by default — open-mode safe. Set via env or .env file.
    # Used by /api/v1/funnel/stripe-webhook to verify HMAC and process events.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_publishable_key: str = ""

    # --- R2 / S3 media upload (spec §2.5 MediaService.upload_to_r2) ---
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_public_base_url: str = ""

    # ---- legacy-name bridges (agents read these via getattr) ----
    @property
    def FACEBOOK_APP_ID(self) -> str | None:
        return None  # not needed for posting; explicit None keeps agents disabled-safe

    @property
    def FACEBOOK_APP_SECRET(self) -> str | None:
        return None

    @property
    def FACEBOOK_ACCESS_TOKEN(self) -> str | None:
        return self.meta_page_token or self.meta_access_token or None

    @property
    def FACEBOOK_PAGE_ID(self) -> str | None:
        return self.meta_page_id or None

    @property
    def FACEBOOK_AGENT_ENABLED(self) -> bool:
        return bool(self.FACEBOOK_ACCESS_TOKEN and self.FACEBOOK_PAGE_ID)

    @property
    def LINE_CHANNEL_ID(self) -> str | None:  # noqa: N802 - legacy contract
        return self.line_channel_id or None

    @property
    def LINE_CHANNEL_SECRET(self) -> str | None:  # noqa: N802
        return self.line_channel_secret or None

    @property
    def LINE_CHANNEL_ACCESS_TOKEN(self) -> str | None:  # noqa: N802
        return self.line_channel_access_token or None

    @property
    def LINE_ADMIN_USER_ID(self) -> str | None:  # noqa: N802
        return self.line_admin_user_id or None

    @property
    def LINE_AGENT_ENABLED(self) -> bool:  # noqa: N802
        return self.line_agent_enabled

    @property
    def DASHBOARD_URL(self) -> str:  # noqa: N802
        return self.dashboard_url

    @property
    def SITE_REBUILD_WEBHOOK_MAP(self) -> dict[str, str]:  # noqa: N802
        return _parse_webhook_map(self.site_rebuild_webhooks)


settings = Settings()


# ---------------------------------------------------------------------------
# Test helper — reset the global settings singleton
# ---------------------------------------------------------------------------
def get_settings(**overrides: Any) -> Settings:
    """Return the global settings, optionally recreating it with overrides.

    Production code should just ``from backend.app.config import settings``.
    Tests that need to flip a flag without leaking into the next test
    should call ``reset_settings(enable_tenant_scoping=True)`` instead of
    mutating ``settings`` in place — the helper rebinds *every* module
    that already imported ``settings`` so ``from backend.app.config import
    settings`` and ``from backend.app.auth import settings`` stay in sync
    when the test rebinds.
    """
    global settings
    if overrides:
        settings = Settings(**overrides, _env_file=None)
        # Rebind in modules that captured the old instance at import time.
        # This is the reason tests previously had to do
        # ``cfg.settings = cfg.Settings(_env_file=None); auth_mod.settings = cfg.settings``
        # manually — now one call is enough.
        try:
            import backend.app.auth as _auth_mod  # noqa: WPS433

            _auth_mod.settings = settings
        except ImportError:
            pass
        try:
            import backend.app.tenant as _tenant_mod  # noqa: WPS433

            # tenant.py reads settings dynamically, nothing to rebind
            pass
        except ImportError:
            pass
        try:
            import backend.app.metrics as _metrics_mod  # noqa: WPS433

            pass
        except ImportError:
            pass
    return settings


def reset_settings(**overrides: Any) -> Settings:
    """Alias for get_settings — clearer intent in tests."""
    return get_settings(**overrides)
