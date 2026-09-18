"""Safety and operational coverage for the no-Docker local pilot launcher."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "local_pilot.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("local_pilot", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _clean_environment() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("YOUTUBE_") or key.startswith("SMTP_"):
            env.pop(key, None)
    return env


def test_local_environment_overrides_remote_and_live_scheduler_settings(tmp_path):
    local_pilot = _load_module()
    state = tmp_path / "state"
    env = local_pilot.local_environment(
        state,
        {
            "ENV": "production",
            "DATABASE_URL": "postgresql+asyncpg://wrong.example/auto_post",
            "PILOT_MODE": "false",
            "YOUTUBE_PRIVACY_STATUS": "public",
            "YOUTUBE_DAILY_UPLOAD_CAP": "99",
            "YOUTUBE_PIPELINE_CONFIRM_LIVE": "1",
        },
    )

    assert env["ENV"] == "development"
    assert env["DATABASE_URL"].startswith("sqlite+aiosqlite:///")
    assert env["PILOT_MODE"] == "true"
    assert env["YOUTUBE_PRIVACY_STATUS"] == "private"
    assert env["YOUTUBE_DAILY_UPLOAD_CAP"] == "4"
    assert env["LOCAL_PILOT_BACKUP_RETENTION_DAYS"] == "14"
    assert env["PILOT_TEST_ASSET_DIR"] == str((state / "assets").resolve())
    assert env["REDIS_URL"] == "memory://"
    assert env["LOG_LEVEL"] == "INFO"
    assert env["JWT_SECRET"] == ""
    assert env["JWT_SECRET_FILE"] == ""
    assert "YOUTUBE_PIPELINE_CONFIRM_LIVE" not in env


def test_blank_operator_template_values_do_not_mask_dotenv_credentials(tmp_path):
    local_pilot = _load_module()
    state = tmp_path / "state"
    local_pilot.ensure_layout(state)

    operator_env = local_pilot._read_operator_env(state / "pilot.env", {})
    assert not {key for key in operator_env if key.startswith("YOUTUBE_")}
    assert operator_env == {"SMTP_PORT": "587", "SMTP_USE_TLS": "true"}


def test_init_creates_isolated_sqlite_schema_and_credential_stub(tmp_path):
    state = tmp_path / "local-state"
    run = subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state), "init"],
        cwd=REPO,
        env=_clean_environment(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode == 0, f"stdout:\n{run.stdout}\nstderr:\n{run.stderr}"
    assert "privacy=private cap=4/UTC-day retention=14d" in run.stdout
    assert (state / "assets").is_dir()
    assert (state / "pilot.env").is_file()

    with sqlite3.connect(state / "auto_post.db") as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"reels_queue", "pilot_uploads", "approval_audit_log"} <= tables


def test_status_accepts_file_backed_oauth_without_printing_credentials(tmp_path, capsys):
    local_pilot = _load_module()
    state = tmp_path / "local-state"
    local_pilot.ensure_layout(state)
    client_secret = state / "youtube-client-secret"
    refresh_token = state / "youtube-refresh-token"
    client_secret.write_text("client-secret-value\n", encoding="utf-8")
    refresh_token.write_text("refresh-token-value\n", encoding="utf-8")
    (state / "pilot.env").write_text(
        "\n".join(
            [
                "YOUTUBE_CLIENT_ID=local-client-id",
                f"YOUTUBE_CLIENT_SECRET_FILE={client_secret}",
                f"YOUTUBE_REFRESH_TOKEN_FILE={refresh_token}",
            ]
        ),
        encoding="utf-8",
    )

    # Keep the Windows process environment intact: the launcher itself passes
    # it to subprocesses, while only YouTube/SMTP values are removed here.
    env = local_pilot.local_environment(state, _clean_environment())
    assert local_pilot._oauth_ready(env)
    assert local_pilot.print_status(state, env) == 1  # schema has not been initialized
    output = capsys.readouterr().out
    assert "YouTube OAuth: configured" in output
    assert "client-secret-value" not in output
    assert "refresh-token-value" not in output


def test_backup_and_restore_read_drill_are_local_and_non_destructive(tmp_path):
    state = tmp_path / "local-state"
    env = _clean_environment()
    init = subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state), "init"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert init.returncode == 0, init.stderr

    backup = subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state), "backup"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert backup.returncode == 0, backup.stderr
    archive = next((state / "backups").glob("auto-post-*.sqlite3"))

    drill = subprocess.run(
        [sys.executable, str(SCRIPT), "--state-dir", str(state), "restore-check", str(archive)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert drill.returncode == 0, drill.stderr
    assert "pilot_uploads readable" in drill.stdout
    assert not list(state.glob("restore-drill-*.db"))


def test_live_publish_and_retention_require_explicit_confirmation(tmp_path):
    local_pilot = _load_module()
    state = tmp_path / "state"
    env = local_pilot.local_environment(state, {})

    try:
        local_pilot.publish_approved(state, env, confirmed=False)
    except local_pilot.LocalPilotError as exc:
        assert "publish --yes" in str(exc)
    else:
        raise AssertionError("publish must refuse without --yes")

    try:
        local_pilot.cleanup_expired(state, env, confirmed=False)
    except local_pilot.LocalPilotError as exc:
        assert "cleanup --yes" in str(exc)
    else:
        raise AssertionError("cleanup must refuse without --yes")


def test_ui_is_bound_to_loopback_and_refuses_a_fallback_port(monkeypatch):
    local_pilot = _load_module()
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        local_pilot.shutil,
        "which",
        lambda executable: "C:/tools/bun.exe" if executable == "bun" else None,
    )

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(local_pilot.subprocess, "run", fake_run)
    assert local_pilot.serve_ui() == 0
    assert captured["command"] == [
        "C:/tools/bun.exe",
        "run",
        "dev",
        "--",
        "--host",
        "127.0.0.1",
        "--strictPort",
    ]
