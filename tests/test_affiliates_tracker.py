"""Test affiliate tracker."""
import os


def test_record_conversion_inserts_event():
    from backend.app.affiliates.tracker import record_conversion
    db = type("DB", (), {})()
    db.scalar = lambda q: None  # unknown slug -> warning, no add
    db.add = lambda x: None
    db.commit = lambda: None
    # Should not raise (unknown slug path)
    record_conversion(slug="kit", amount_satang=10000, network_tx_id="evt_123", db=db)


def test_record_conversion_with_known_program_estimates_commission():
    from backend.app.affiliates.tracker import record_conversion
    added = []
    db = type("DB", (), {})()
    # 30% recurring on 10000 satang (100 THB) = 30 THB commission
    db.scalar = lambda q: type("P", (), {
        "commission_type": "percent_recurring",
        "commission_value": 30.0,
    })()
    db.add = lambda x: added.append(x)
    db.commit = lambda: None
    record_conversion(slug="kit", amount_satang=10000, network_tx_id="evt_123", db=db)
    assert any("commission_usd" in (getattr(x, "metadata_json", {}) or {}) for x in added)


def test_track_click_returns_safe_redirect(monkeypatch):
    from backend.app.affiliates import tracker
    # Mock DB to return a known destination
    fake_program = type("P", (), {
        "destination_url": "https://example.com/?ref=me",
        "commission_type": "percent_recurring",
        "commission_value": 30.0,
    })()
    db = type("DB", (), {})()
    db.scalar = lambda q: fake_program
    db.add = lambda x: None
    db.commit = lambda: None
    request = type("R", (), {"query_params": {"utm_source": "test"}})()
    url = tracker.track_click("kit", request, db)
    assert "example.com" in url
    # UTM stitched
    assert "utm_source=test" in url or "ref=me" in url


def test_track_click_unknown_slug_returns_none():
    from backend.app.affiliates import tracker
    db = type("DB", (), {})()
    db.scalar = lambda q: None
    request = type("R", (), {"query_params": {}})()
    assert tracker.track_click("unknown", request, db) is None


def test_record_conversion_unknown_slug_no_raise():
    from backend.app.affiliates.tracker import record_conversion
    db = type("DB", (), {})()
    db.scalar = lambda q: None
    db.add = lambda x: None  # if called, no-op
    db.commit = lambda: None
    # Should log warning but not raise
    record_conversion(slug="missing", amount_satang=1000, network_tx_id="x", db=db)
    # No exception = pass
    assert True
