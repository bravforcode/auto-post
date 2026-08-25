"""Setup/diagnostic helper tests (pure logic — no network)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from _yt_common import client_id_looks_valid, consent_page_rejects_client  # noqa: E402


def test_client_id_format():
    assert client_id_looks_valid("1234-abc.apps.googleusercontent.com")
    assert not client_id_looks_valid("")  # empty
    assert not client_id_looks_valid("AIzaSyABC123")  # that's an API key!
    assert not client_id_looks_valid("BOGUS")  # no suffix
    assert not client_id_looks_valid("x.apps.googleusercontent.com.extra")


def test_consent_rejection_markers():
    assert consent_page_rejects_client("Error 401: invalid_client ... flowName=GeneralOAuthFlow")
    assert consent_page_rejects_client('{"error": "invalid_client"}')
    assert not consent_page_rejects_client("<html>Sign in with Google</html>")
    assert not consent_page_rejects_client("")


def test_classify_google_json(tmp_path):
    from _yt_common import classify_google_json

    sa = tmp_path / "gen-lang-client-x.json"
    sa.write_text(
        '{"type":"service_account","private_key":"-----BEGIN","client_email":"gen@proj.iam.gserviceaccount.com"}',
        encoding="utf-8",
    )
    kind, data = classify_google_json(str(sa))
    assert kind == "service_account" and data["type"] == "service_account"

    oc = tmp_path / "client_secret_x.json"
    oc.write_text(
        '{"installed":{"client_id":"a.apps.googleusercontent.com","client_secret":"s"}}',
        encoding="utf-8",
    )
    kind, data = classify_google_json(str(oc))
    assert kind == "oauth_client" and data["client_id"].endswith(".apps.googleusercontent.com")

    assert classify_google_json(str(tmp_path / "nope.json"))[0] == "unknown"
