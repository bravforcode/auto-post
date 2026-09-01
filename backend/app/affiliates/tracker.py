"""Affiliate click tracking + conversion reconciliation.

Clicks go through /go/<slug> (existing v1 endpoint). This module adds:
- UTM stitching on every redirect
- Conversion recording when a network reports a sale
- Commission estimation for the funnel dashboard

Does NOT do real-time affiliate network API calls (those are out of scope
for v1). Conversion recording is fed by webhook handlers from networks
that have postback URLs (Shopee, Lazada via their respective affiliate
portals; Kit via Stripe subscription events).
"""
from __future__ import annotations
import logging
from datetime import datetime, UTC
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
from sqlalchemy import select
from backend.models.content_engine import FunnelEvent, AffiliateProgram

logger = logging.getLogger(__name__)


def track_click(slug: str, request, db) -> str | None:
    """Resolve a click, log it, and return the destination URL with UTM stitched.

    Returns None if the program is not found.
    """
    program = db.scalar(select(AffiliateProgram).where(AffiliateProgram.slug == slug))
    if not program:
        return None
    # Stitch UTM params onto the destination
    dest = program.destination_url
    utm_params = {}
    if hasattr(request, "query_params"):
        for k, v in request.query_params.items():
            if k.startswith("utm_") and v:
                utm_params[k] = v
    if utm_params:
        parsed = urlparse(dest)
        existing = parse_qs(parsed.query)
        for k, v in utm_params.items():
            existing[k] = [v]
        new_query = urlencode(existing, doseq=True)
        dest = urlunparse(parsed._replace(query=new_query))
    # Log the click
    db.add(FunnelEvent(
        event_type="affiliate_click",
        metadata_json={"program_slug": slug, "utm": utm_params, "dest": dest[:200]},
    ))
    db.commit()
    logger.info("affiliate_click slug=%s dest=%s", slug, dest[:100])
    return dest


def record_conversion(*, slug: str, amount_satang: int, network_tx_id: str, db) -> None:
    """Record a conversion from a network postback/webhook.

    Estimates commission based on the program's commission_value
    (for percent / percent_recurring types).
    """
    program = db.scalar(select(AffiliateProgram).where(AffiliateProgram.slug == slug))
    if not program:
        logger.warning("conversion_unknown_slug slug=%s", slug)
        return
    commission_usd = 0.0
    if program.commission_type in ("percent", "percent_recurring"):
        commission_usd = (amount_satang / 100) * (program.commission_value / 100.0)
    elif program.commission_type == "fixed":
        commission_usd = program.commission_value
    db.add(FunnelEvent(
        event_type="affiliate_conversion",
        metadata_json={
            "program_slug": slug,
            "network_tx_id": network_tx_id,
            "amount_satang": amount_satang,
            "commission_usd": commission_usd,
        },
    ))
    db.commit()
    logger.info("affiliate_conversion slug=%s commission_usd=%.2f", slug, commission_usd)
