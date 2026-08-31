"""Test FTC + Thai affiliate disclosure auto-append."""


def test_thai_caption_gets_thai_disclosure():
    from backend.app.compliance.disclosure import add_disclosure
    out = add_disclosure(text="ลองใช้ดูสิ", hashtags=[], language="th", has_affiliate=True)
    assert "โฆษณา" in out or "สนับสนุน" in out


def test_english_caption_gets_english_disclosure():
    from backend.app.compliance.disclosure import add_disclosure
    out = add_disclosure(text="Check this out", hashtags=[], language="en", has_affiliate=True)
    assert "#ad" in out.lower() or "#sponsored" in out.lower() or "affiliate" in out.lower()


def test_no_disclosure_when_not_affiliate():
    from backend.app.compliance.disclosure import add_disclosure
    out = add_disclosure(text="Hi world", hashtags=[], language="en", has_affiliate=False)
    # No disclosure markers
    assert "โฆษณา" not in out
    assert "#ad" not in out.lower()


def test_disclosure_at_start():
    from backend.app.compliance.disclosure import add_disclosure
    out = add_disclosure(text="Real content", hashtags=[], language="th", has_affiliate=True)
    # Disclosure should be at the start (before "Real content")
    assert out.index("โฆษณา") < out.index("Real content")


def test_anonymize_id_deterministic():
    from backend.app.compliance.disclosure import anonymize_id
    a = anonymize_id("user_123")
    b = anonymize_id("user_123")
    assert a == b
    assert a.startswith("anon_")
    assert len(a) == 21  # "anon_" + 16 hex


def test_anonymize_id_different_users_different_anons():
    from backend.app.compliance.disclosure import anonymize_id
    a = anonymize_id("user_a")
    b = anonymize_id("user_b")
    assert a != b
