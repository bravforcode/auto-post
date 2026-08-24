"""Media service — spec §2.5: MediaService.upload_to_r2(file_path) -> public_url.

Cloudflare R2 via S3-compatible boto3 API. Env-gated: requires
R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET,
R2_PUBLIC_BASE_URL (see .env.example). Raises RuntimeError with an explicit
message when unconfigured — callers must not silently skip publishing.
"""
from pathlib import Path

import boto3
from botocore.client import Config as BotoConfig

from backend.app.config import settings

CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}


def _require_config() -> None:
    missing = [
        name
        for name in (
            "r2_account_id",
            "r2_access_key_id",
            "r2_secret_access_key",
            "r2_bucket",
            "r2_public_base_url",
        )
        if not getattr(settings, name, "")
    ]
    if missing:
        raise RuntimeError(
            "R2 upload not configured — set env vars: "
            + ", ".join(m.upper() for m in missing)
            + " (see .env.example)"
        )


def upload_to_r2(file_path: Path, key_prefix: str = "clips") -> str:
    """Upload a local file to R2 and return its public URL."""
    _require_config()
    file_path = Path(file_path)
    if not file_path.is_file():
        raise FileNotFoundError(f"clip file not found: {file_path}")
    ext = file_path.suffix.lower()
    content_type = CONTENT_TYPES.get(ext)
    if content_type is None:
        raise ValueError(f"unsupported media type: {ext}")

    key = f"{key_prefix}/{file_path.name}"
    s3 = boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        config=BotoConfig(signature_version="s3v4"),
        region_name="auto",
    )
    s3.upload_file(
        str(file_path),
        settings.r2_bucket,
        key,
        ExtraArgs={"ContentType": content_type},
    )
    return f"{settings.r2_public_base_url.rstrip('/')}/{key}"
