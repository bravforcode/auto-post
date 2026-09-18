"""
Standalone settings — spec §1: "รวม META_* + FACEBOOK_* ให้เป็น META_* เดียว".

Legacy consumers (backend/agents/social/*) read UPPERCASE attributes via
getattr(settings, "FACEBOOK_ACCESS_TOKEN", None) — the uppercase @property
bridge below feeds them from the unified META_*/LINE_* env fields WITHOUT
touching agent files (spec §6 does not list social agents as modified).
"""
import os
import sys
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_ALLOWED_ENVIRONMENTS = frozenset({"development", "staging", "production"})


def normalize_environment(value: Any) -> str:
    """Normalize a deployment environment and reject unknown values."""
    if not isinstance(value, str):
        raise ValueError("ENV must be one of: development, staging, production")
    normalized = value.strip().lower()
    if normalized not in _ALLOWED_ENVIRONMENTS:
        raise ValueError("ENV must be one of: development, staging, production")
    return normalized


def _parse_webhook_map(raw: str) -> dict[str, str]:
    """'site_a=https://x,site_b=https://y' -> {'site_a': 'https://x', ...}"""
    out: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            k, _, v = part.partition("=")
            out[k.strip()] = v.strip()
    return out


_SECRET_FILE_FIELDS: tuple[tuple[str, str], ...] = (
    ("jwt_secret", "jwt_secret_file"),
    ("database_url", "database_url_file"),
    ("youtube_client_secret", "youtube_client_secret_file"),
    ("youtube_refresh_token", "youtube_refresh_token_file"),
    ("smtp_password", "smtp_password_file"),
    ("meta_page_token", "meta_page_token_file"),
    ("tiktok_access_token", "tiktok_access_token_file"),
    ("r2_secret_access_key", "r2_secret_access_key_file"),
    ("openai_api_key", "openai_api_key_file"),
    ("anthropic_api_key", "anthropic_api_key_file"),
    ("video_analysis_worker_token", "video_analysis_worker_token_file"),
    ("stripe_secret_key", "stripe_secret_key_file"),
    ("stripe_webhook_secret", "stripe_webhook_secret_file"),
)


def _read_secret_file(path: str, *, strip: bool = True) -> str:
    """Read a secret file, optionally preserving bytes for strict validation."""
    try:
        with open(path, encoding="utf-8") as handle:
            value = handle.read()
            return value.strip() if strip else value
    except OSError:
        return ""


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
    # ``tenant_mode`` is authoritative for staging/production. ``None`` keeps
    # development's documented single-tenant default. The legacy boolean is
    # deprecated and only provides development compatibility when TENANT_MODE
    # is unset; an explicit TENANT_MODE always wins.
    tenant_mode: str | None = None
    enable_tenant_scoping: bool = False
    # The tenant the Celery worker / cron runs as. Set via env
    # DEFAULT_TENANT_ID per worker. Multi-tenant system tasks fail closed
    # when this is empty rather than falling back to an ID-only lookup.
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


    # --- Controlled YouTube private pilot ---
    # Pilot mode is intentionally opt-in. All publish-time checks live in
    # backend.app.pilot as well, so a stale process cannot bypass these values.
    pilot_mode: bool = False
    pilot_test_asset_dir: str = ""
    pilot_retention_days: int = 14
    pilot_metadata_marker: str = "AUTO-POST PILOT"
    youtube_daily_upload_cap: int = 4

    # File-backed OAuth secrets let Docker secrets be used without copying a
    # credential into a Compose environment variable.
    youtube_client_secret_file: str = ""
    youtube_refresh_token_file: str = ""

    # --- Auth (JWT) ---
    # Resolve order: env JWT_SECRET, then file at $JWT_SECRET_FILE
    # (Docker secrets / k8s projected volumes). The file-based path is
    # set by docker-compose.prod.yml so a single env var is enough to
    # wire it up — no shell pipe required.
    jwt_secret: str = ""  # empty + development => open mode (local dev only)
    jwt_algorithm: str = "HS256"
    # Rotation currently supports only a single-process development topology.
    # Other topologies fail closed until a shared coordination protocol is
    # implemented and tested; process-local settings cannot converge safely.
    jwt_rotation_coordination: str = "single_process"
    # A separate operator confirmation is required before process-local
    # rotation is allowed. The coordination value alone is not evidence that
    # the running topology actually has one API process.
    jwt_rotation_single_process_confirmed: bool = False

    @model_validator(mode="before")
    @classmethod
    def _load_file_backed_secrets(cls, data: Any) -> Any:
        """Load Docker/Kubernetes secret files only when the value is unset.

        Plain environment variables deliberately win over their ``*_FILE``
        counterpart, which keeps local development and emergency credential
        rotation predictable.
        """
        if not isinstance(data, dict):
            return data
        values = dict(data)
        for value_field, file_field in _SECRET_FILE_FIELDS:
            if values.get(value_field):
                continue
            path = values.get(file_field)
            if path:
                secret = _read_secret_file(
                    str(path),
                    strip=value_field != "jwt_secret",
                )
                if secret:
                    values[value_field] = secret
        return values

    jwt_secret_file: str = ""  # path to file containing jwt_secret
    access_token_expire_minutes: int = 60 * 12

    database_url_file: str = ""

    # --- Security: CORS + CSRF ---
    # Comma-separated origin list. Empty = "*" (dev only). Staging/production MUST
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

    # --- Social Video Reader hybrid worker ---
    # The API/Celery control plane never downloads media itself. It calls a
    # separate worker (normally on the operator's PC/WSL) over this URL.
    video_analysis_worker_url: str = ""
    video_analysis_worker_token: str = ""
    video_analysis_worker_token_file: str = ""
    video_analysis_timeout_sec: int = 900
    video_analysis_cleanup_alert_hours: int = 2
    # Per-process hard ceilings for one analysis worker. The durable run lease
    # remains the cross-process guard; these values stop one worker from
    # accepting an accidentally unbounded request.
    video_analysis_max_concurrent_jobs: int = 2
    video_analysis_max_frames: int = 3600
    video_analysis_max_chars: int = 100_000
    video_analysis_max_seconds: int = 3600

    # --- AI ---
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    openai_api_key_file: str = ""
    anthropic_api_key_file: str = ""

    # --- Publish webhooks: SITE_REBUILD_WEBHOOKS=site_a=https://...,site_b=... ---
    site_rebuild_webhooks: str = ""
    # Optional shared secret. When set, the rebuild webhook includes an
    # X-Rebuild-Signature: sha256=<hex> header so the receiver can reject
    # calls without the matching HMAC. Without a secret, the webhook is
    # signed by nothing — anyone who learns the URL can trigger a rebuild.
    site_rebuild_webhook_secret: str = ""

    meta_page_token_file: str = ""
    tiktok_access_token_file: str = ""

    # --- Stripe (funnel webhook receiver) ---
    # Empty by default — open-mode safe. Set via env or .env file.
    # Used by /api/v1/funnel/stripe-webhook to verify HMAC and process events.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_publishable_key: str = ""

    stripe_secret_key_file: str = ""
    stripe_webhook_secret_file: str = ""

    # --- R2 / S3 media upload (spec §2.5 MediaService.upload_to_r2) ---
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_public_base_url: str = ""

    r2_secret_access_key_file: str = ""

    # --- SMTP operator alerts ---
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_password_file: str = ""
    smtp_from: str = ""
    smtp_to: str = ""  # comma-separated recipients
    smtp_use_tls: bool = True


    @model_validator(mode="after")
    def _validate_pilot_safety(self) -> "Settings":
        """Reject configuration that could make a pilot upload discoverable."""
        environment = normalize_environment(self.env)
        if self.pilot_mode and self.youtube_privacy_status != "private":
            raise ValueError(
                "PILOT_MODE=true requires YOUTUBE_PRIVACY_STATUS=private"
            )
        if self.youtube_daily_upload_cap < 1:
            raise ValueError("YOUTUBE_DAILY_UPLOAD_CAP must be at least 1")
        if self.pilot_retention_days < 1:
            raise ValueError("PILOT_RETENTION_DAYS must be at least 1")
        if self.pilot_mode and not self.pilot_metadata_marker.strip():
            raise ValueError("PILOT_METADATA_MARKER must not be empty in pilot mode")
        if environment in {"production", "staging"} and self.site_rebuild_webhooks.strip():
            if _parse_webhook_map(self.site_rebuild_webhooks) and not self.site_rebuild_webhook_secret.strip():
                raise ValueError("production configured webhook requires a webhook secret")
        if self.video_analysis_max_concurrent_jobs < 1:
            raise ValueError("VIDEO_ANALYSIS_MAX_CONCURRENT_JOBS must be at least 1")
        if self.video_analysis_max_frames < 1:
            raise ValueError("VIDEO_ANALYSIS_MAX_FRAMES must be at least 1")
        if self.video_analysis_max_chars < 1:
            raise ValueError("VIDEO_ANALYSIS_MAX_CHARS must be at least 1")
        if self.video_analysis_max_seconds < 1:
            raise ValueError("VIDEO_ANALYSIS_MAX_SECONDS must be at least 1")
        return self

    @model_validator(mode="after")
    def _validate_security_modes(self) -> "Settings":
        self.env = normalize_environment(self.env)
        tenant_mode = (self.tenant_mode or "").strip().lower()
        if tenant_mode and tenant_mode not in {"single", "multi"}:
            raise ValueError("TENANT_MODE must be 'single' or 'multi'")
        if tenant_mode == "single" and self.enable_tenant_scoping:
            raise ValueError(
                "TENANT_MODE=single conflicts with ENABLE_TENANT_SCOPING=true"
            )
        coordination = (self.jwt_rotation_coordination or "").strip().lower()
        if coordination not in {"single_process", "shared_redis"}:
            raise ValueError(
                "JWT_ROTATION_COORDINATION must be 'single_process' or 'shared_redis'"
            )
        self.tenant_mode = tenant_mode or None
        self.jwt_rotation_coordination = coordination
        return self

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


class _SettingsReference:
    """Late-bound facade that keeps ``from ... import settings`` refreshable.

    Older modules imported the singleton during import. Tests and runtime
    configuration reloads then replaced ``config.settings`` while those modules
    silently kept the old object. The facade resolves the module attribute on
    every access, including direct test assignments to ``config.settings``.
    """

    __slots__ = ("_value",)

    def __init__(self, value: Settings) -> None:
        object.__setattr__(self, "_value", value)

    def _target(self) -> Settings:
        current = vars(sys.modules[__name__]).get("settings")
        if current is self:
            return object.__getattribute__(self, "_value")
        if isinstance(current, Settings):
            return current
        return object.__getattribute__(self, "_value")

    def replace(self, value: Settings) -> None:
        object.__setattr__(self, "_value", value)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._target(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name == "_value":
            object.__setattr__(self, name, value)
        else:
            setattr(self._target(), name, value)

    def __repr__(self) -> str:
        return repr(self._target())


_settings_reference = _SettingsReference(Settings())
settings: Settings | _SettingsReference = _settings_reference


def get_settings(**overrides: Any) -> Settings:
    """Return the current settings object, optionally replacing it for a test.

    Production code may use either this helper or the exported ``settings``
    facade. Both see a replacement immediately; code no longer needs a list of
    hand-maintained module rebinds.
    """
    global settings
    if overrides:
        _settings_reference.replace(Settings(**overrides, _env_file=None))
        settings = _settings_reference
    current = settings
    if isinstance(current, _SettingsReference):
        return current._target()
    return current


def resolve_tenant_mode(active: Any | None = None) -> str:
    """Resolve the authoritative mode with development legacy compatibility."""
    current = active if active is not None else get_settings()
    requested = str(getattr(current, "tenant_mode", "") or "").strip().lower()
    if requested in {"single", "multi"}:
        return requested
    return "multi" if bool(getattr(current, "enable_tenant_scoping", False)) else "single"


def is_multi_tenant_mode(active: Any | None = None) -> bool:
    return resolve_tenant_mode(active) == "multi"


def tenant_mode_is_explicit(active: Any | None = None) -> bool:
    """Return whether the authoritative TENANT_MODE value was supplied.

    ``ENABLE_TENANT_SCOPING`` remains a development compatibility inference
    for old callers, but it is never sufficient to make staging or production
    startup unambiguous.
    """
    current = active if active is not None else get_settings()
    requested = str(getattr(current, "tenant_mode", "") or "").strip().lower()
    return requested in {"single", "multi"}


def validate_tenant_startup(active: Any | None = None) -> None:
    """Reject tenant configurations that cannot be operated safely."""
    current = active if active is not None else get_settings()
    environment = normalize_environment(getattr(current, "env", "development"))
    if environment in {"staging", "production"} and not tenant_mode_is_explicit(current):
        raise RuntimeError(
            f"Refusing to start: ENV={getattr(current, 'env', environment)} "
            "requires explicit TENANT_MODE=single or TENANT_MODE=multi"
        )
    if not is_multi_tenant_mode(current):
        return
    if not str(getattr(current, "jwt_secret", "") or "").strip():
        raise RuntimeError("Refusing to start: multi-tenant mode requires JWT_SECRET")
    if environment in {"staging", "production"} and not str(
        getattr(current, "default_tenant_id", "") or ""
    ).strip():
        raise RuntimeError(
            "Refusing to start: multi-tenant system tasks require DEFAULT_TENANT_ID"
        )


def reset_settings(**overrides: Any) -> Settings:
    """Replace settings from the current environment, primarily for tests.

    Unlike :func:`get_settings` without overrides, this always constructs a
    fresh object and restores the exported late-bound facade. That gives test
    fixtures one isolation primitive even when an older test assigned
    ``config.settings`` directly.
    """
    global settings
    value = Settings(**overrides, _env_file=None)
    _settings_reference.replace(value)
    settings = _settings_reference
    return value
