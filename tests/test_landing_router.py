"""Test landing router (UTM + A/B variant capture)."""
import os


def test_build_landing_context_captures_utm():
    from backend.app.landing.router import build_landing_context
    from unittest.mock import MagicMock
    request = MagicMock()
    request.query_params = {"utm_source": "fb", "utm_campaign": "summer", "variant": "treatment"}
    ctx = build_landing_context(slug="kit", request=request, user_id="u1")
    assert ctx["utm_source"] == "fb"
    assert ctx["utm_campaign"] == "summer"
    assert ctx["variant"] == "treatment"


def test_build_landing_context_assigns_variant_when_missing():
    from backend.app.landing.router import build_landing_context
    from unittest.mock import MagicMock
    request = MagicMock()
    request.query_params = {}  # no variant
    request.cookies = {}
    ctx = build_landing_context(slug="kit", request=request, user_id="u2")
    assert "variant" in ctx
    assert ctx["variant"] in ("control", "benefit_led", "social_proof_led")


def test_build_landing_context_uses_cookie_variant():
    """If variant is in cookies, use it (sticky assignment)."""
    from backend.app.landing.router import build_landing_context
    from unittest.mock import MagicMock
    request = MagicMock()
    request.query_params = {}
    request.cookies = {"ab_variant": "social_proof_led"}
    ctx = build_landing_context(slug="kit", request=request, user_id="u3")
    assert ctx["variant"] == "social_proof_led"


def test_build_landing_context_empty_utm():
    from backend.app.landing.router import build_landing_context
    from unittest.mock import MagicMock
    request = MagicMock()
    request.query_params = {}
    request.cookies = {}
    ctx = build_landing_context(slug="x", request=request)
    assert ctx["utm"] == {}
    assert ctx["utm_source"] == ""
    assert ctx["utm_campaign"] == ""


def test_build_landing_context_includes_slug_and_timestamp():
    from backend.app.landing.router import build_landing_context
    from unittest.mock import MagicMock
    request = MagicMock()
    request.query_params = {}
    request.cookies = {}
    ctx = build_landing_context(slug="shopee-th", request=request, user_id="u5")
    assert ctx["slug"] == "shopee-th"
    assert "generated_at" in ctx
    assert "T" in ctx["generated_at"]  # ISO 8601 format
