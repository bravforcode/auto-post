"""Affiliate program catalog. Network-specific data for Shopee TH, Lazada TH,
Kit (ConvertKit), Awin, PartnerStack, Jasper, ElevenLabs, etc.

Commission rates are PUBLIC, sourced from each network's affiliate page
as of 2026-08-31. Verify before changing.
"""
from __future__ import annotations

# Commission rates: (network, slug, name, category, dest_url, comm_type, comm_value, cookie_days)
DEFAULT_PROGRAMS = [
    # Thai-local
    {
        "slug": "shopee-th",
        "name": "Shopee Thailand Affiliate",
        "network": "shopee",
        "category": "marketplace",
        "destination_url": "https://shopee.co.th/affiliate",
        "commission_type": "percent",
        "commission_value": 3.0,
        "cookie_days": 7,
        "site": "site_b",
    },
    {
        "slug": "lazada-th",
        "name": "Lazada Thailand Affiliate",
        "network": "lazada",
        "category": "marketplace",
        "destination_url": "https://www.lazada.co.th/affiliate",
        "commission_type": "percent",
        "commission_value": 5.0,
        "cookie_days": 7,
        "site": "site_b",
    },
    # Global SaaS — recurring commissions
    {
        "slug": "kit",
        "name": "Kit (ConvertKit)",
        "network": "kit",
        "category": "email-marketing",
        "destination_url": "https://www.kit.com/affiliates",
        "commission_type": "percent_recurring",
        "commission_value": 50.0,
        "cookie_days": 90,
        "site": "site_a",
    },
    {
        "slug": "jasper",
        "name": "Jasper AI",
        "network": "jasper",
        "category": "ai-tools",
        "destination_url": "https://www.jasper.ai/legal/affiliates",
        "commission_type": "percent_recurring",
        "commission_value": 30.0,
        "cookie_days": 14,
        "site": "site_a",
    },
    {
        "slug": "elevenlabs",
        "name": "ElevenLabs",
        "network": "elevenlabs",
        "category": "ai-tools",
        "destination_url": "https://elevenlabs.io/affiliates",
        "commission_type": "percent_recurring",
        "commission_value": 22.0,
        "cookie_days": 60,
        "site": "site_a",
    },
    {
        "slug": "aweber",
        "name": "AWeber",
        "network": "aweber",
        "category": "email-marketing",
        "destination_url": "https://www.aweber.com/advocates.htm",
        "commission_type": "percent_recurring",
        "commission_value": 50.0,
        "cookie_days": 365,
        "site": "site_a",
    },
    {
        "slug": "awin-shareasale",
        "name": "Awin (ShareASale successor)",
        "network": "awin",
        "category": "network",
        "destination_url": "https://www.awin.com/us/getting-started",
        "commission_type": "varies",
        "commission_value": 0.0,
        "cookie_days": 30,
        "site": "site_a",
    },
    {
        "slug": "partnerstack",
        "name": "PartnerStack",
        "network": "partnerstack",
        "category": "network",
        "destination_url": "https://www.partnerstack.com/",
        "commission_type": "varies",
        "commission_value": 0.0,
        "cookie_days": 60,
        "site": "site_a",
    },
    {
        "slug": "hostinger",
        "name": "Hostinger",
        "network": "hostinger",
        "category": "hosting",
        "destination_url": "https://affiliates.hostinger.com",
        "commission_type": "percent",
        "commission_value": 40.0,
        "cookie_days": 30,
        "site": "site_a",
    },
    {
        "slug": "digitalocean",
        "name": "DigitalOcean",
        "network": "digitalocean",
        "category": "hosting",
        "destination_url": "https://www.digitalocean.com/affiliates",
        "commission_type": "percent_recurring",
        "commission_value": 10.0,
        "cookie_days": 30,
        "site": "site_a",
    },
]


def seed_default_programs() -> list[dict]:
    """Return the list of default programs. The seeder script inserts these
    into the affiliate_programs table; this function is the source of truth."""
    return list(DEFAULT_PROGRAMS)
