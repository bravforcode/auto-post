"""Test affiliate catalog (10 default programs)."""
def test_catalog_seeds_at_least_four_programs():
    from backend.app.affiliates.catalog import seed_default_programs
    programs = seed_default_programs()
    assert len(programs) >= 4


def test_catalog_programs_have_required_fields():
    from backend.app.affiliates.catalog import seed_default_programs
    programs = seed_default_programs()
    required = ("slug", "name", "network", "category", "destination_url",
                "commission_type", "commission_value", "cookie_days")
    for p in programs:
        for k in required:
            assert k in p, f"program {p.get('slug', '?')} missing {k}"


def test_catalog_includes_thai_programs():
    from backend.app.affiliates.catalog import seed_default_programs
    slugs = {p["slug"] for p in seed_default_programs()}
    assert "shopee-th" in slugs
    assert "lazada-th" in slugs


def test_catalog_includes_recurring_saas_programs():
    from backend.app.affiliates.catalog import seed_default_programs
    slugs = {p["slug"] for p in seed_default_programs()}
    assert "kit" in slugs
    assert "jasper" in slugs
    assert "elevenlabs" in slugs


def test_catalog_recurring_programs_have_recurring_type():
    from backend.app.affiliates.catalog import seed_default_programs
    for p in seed_default_programs():
        if p["slug"] in ("kit", "jasper", "elevenlabs", "aweber", "digitalocean"):
            assert p["commission_type"] == "percent_recurring", (
                f"{p['slug']} should be percent_recurring"
            )


def test_catalog_thai_programs_have_site_b():
    """Thai-market programs should be tagged with site_b."""
    from backend.app.affiliates.catalog import seed_default_programs
    for p in seed_default_programs():
        if p["slug"] in ("shopee-th", "lazada-th"):
            assert p.get("site") == "site_b"
