"""Tests for Stripe settings in backend.app.config.

Verifies that stripe_secret_key, stripe_webhook_secret, stripe_publishable_key
are exposed as settings attributes with env-var backing. Uses the project's
established cfg.settings = cfg.Settings(_env_file=None) pattern to avoid the
importlib.reload() side-effect pitfall.
"""


def test_stripe_settings_unset_when_env_missing(monkeypatch):
    """All 3 keys default to empty string when env vars are absent."""
    for key in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET", "STRIPE_PUBLISHABLE_KEY"):
        monkeypatch.delenv(key, raising=False)
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(_env_file=None)
    assert cfg.settings.stripe_secret_key == ""
    assert cfg.settings.stripe_webhook_secret == ""
    assert cfg.settings.stripe_publishable_key == ""


def test_stripe_settings_loaded_from_env(monkeypatch):
    """All 3 keys load from env when set."""
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_abc")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_xyz")
    monkeypatch.setenv("STRIPE_PUBLISHABLE_KEY", "pk_test_def")
    from backend.app import config as cfg
    cfg.settings = cfg.Settings(_env_file=None)
    assert cfg.settings.stripe_secret_key == "sk_test_abc"
    assert cfg.settings.stripe_webhook_secret == "whsec_xyz"
    assert cfg.settings.stripe_publishable_key == "pk_test_def"