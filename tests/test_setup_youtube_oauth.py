"""Regression coverage for the local OAuth consent helper."""

from __future__ import annotations

import importlib.util
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "setup_youtube_oauth.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("setup_youtube_oauth", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wsl_consent_uses_the_windows_default_browser(monkeypatch):
    oauth_setup = _load_module()
    calls: list[tuple[str, str]] = []
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setattr(
        oauth_setup.shutil,
        "which",
        lambda executable: "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
        if executable == "powershell.exe"
        else None,
    )
    monkeypatch.setattr(
        oauth_setup,
        "_launch_windows_browser",
        lambda powershell, url: calls.append((powershell, url)),
    )

    oauth_setup._open_consent_browser("https://accounts.google.com/example")

    assert calls == [
        (
            "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
            "https://accounts.google.com/example",
        )
    ]
