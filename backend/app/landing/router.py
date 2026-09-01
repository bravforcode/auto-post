"""Landing page router. UTM capture + A/B variant assignment.

Endpoints (would be wired to FastAPI app in a follow-up):
- /p/<slug>  — product landing (affiliate-aware)
- /l/<slug>  — lead magnet (email capture)
- /blog/<slug> — blog post (SEO)
- /success   — post-checkout success

This module exposes `build_landing_context` which is the core function
for assembling the context dict that templates render. FastAPI wiring
is out of scope for v1 (the auto-post flow doesn't have a SPA yet).
"""
from __future__ import annotations
import logging
from datetime import datetime, UTC
from backend.app.landing.ab_test import assign_variant

logger = logging.getLogger(__name__)

# Experiment definitions (v1 — only one experiment)
EXPERIMENTS = {
    "headline": ["control", "benefit_led", "social_proof_led"],
}


def build_landing_context(*, slug: str, request, db=None, user_id: str | None = None) -> dict:
    """Build the context dict for rendering a landing page.

    Captures UTM params, assigns A/B variant, and prepares display data.
    """
    qp = request.query_params
    utm = {k: v for k, v in qp.items() if k.startswith("utm_")}
    # Variant: from query param > cookie > newly assigned
    variant = qp.get("variant")
    if not variant:
        cookies = getattr(request, "cookies", {}) or {}
        variant = cookies.get("ab_variant")
    if not variant:
        user_key = (
            user_id
            or qp.get("uid")
            or (cookies.get("uid") if cookies else None)
            or "anon"
        )
        variant = assign_variant("headline", user_id=user_key, variants=EXPERIMENTS["headline"])
    return {
        "slug": slug,
        "variant": variant,
        "utm": utm,
        "utm_source": utm.get("utm_source", ""),
        "utm_campaign": utm.get("utm_campaign", ""),
        "generated_at": datetime.now(UTC).isoformat(),
    }
