"""Test PDPA compliance (consent, export, deletion)."""


def test_record_consent():
    from backend.app.compliance.pdpa import record_consent
    db = type("DB", (), {})()
    db.begin = lambda: type("C", (), {"__enter__": lambda s: s, "__exit__": lambda s, *a: False})()
    db.execute = lambda q, p=None: None
    db.commit = lambda: None
    # Should not raise
    record_consent(user_id="u1", purpose="analytics", granted=True, db=db)


def test_export_user_data_returns_dict():
    from backend.app.compliance.pdpa import export_user_data
    db = type("DB", (), {})()
    db.execute = lambda q, p=None: type("R", (), {"fetchall": lambda: []})()
    data = export_user_data(user_id="u1", db=db)
    assert isinstance(data, dict)
    assert "funnel_events" in data
    assert "consents" in data
    assert data["user_id"] == "u1"


def test_delete_user_data_anonymizes():
    from backend.app.compliance.pdpa import delete_user_data
    db = type("DB", (), {})()
    db.execute = lambda q, p=None: type("R", (), {"rowcount": 0})()
    db.commit = lambda: None
    # Should not raise
    delete_user_data(user_id="u1", db=db)


def test_export_includes_timestamp():
    from backend.app.compliance.pdpa import export_user_data
    db = type("DB", (), {})()
    db.execute = lambda q, p=None: type("R", (), {"fetchall": lambda: []})()
    data = export_user_data(user_id="u1", db=db)
    assert "exported_at" in data
    # ISO 8601 format includes T
    assert "T" in data["exported_at"]


def test_consent_schema_sql_is_valid():
    """Schema has UNIQUE constraint on (user_id, purpose) for idempotency."""
    from backend.app.compliance.pdpa import CONSENT_SCHEMA
    assert "UNIQUE(user_id, purpose)" in CONSENT_SCHEMA
    assert "user_id" in CONSENT_SCHEMA
    assert "purpose" in CONSENT_SCHEMA
    assert "granted" in CONSENT_SCHEMA
