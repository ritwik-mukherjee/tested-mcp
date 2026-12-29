import json

from harlib import entry, har

from tested_mcp.har_ingest.parser import build_spec
from tested_mcp.har_ingest.scrub import scrub_har
from tested_mcp.har_ingest.secrets import redact

U = "http://app.local/api/login?api_key=qs-secret&page=2"


def sample():
    return har(entry(
        "POST", U,
        req={"email": "a@b.co", "password": "pw-secret", "nested": [{"api_token": "n-secret"}]},
        resp={"token": {"id": 1, "raw": "obj-secret"}, "name": "Ann", "count": 3,
              "secret_number": 5},
        headers={"X-Api-Token": "hdr-secret", "Cookie": "s=ck-secret", "Accept": "*/*"},
        cookies={"s": "ck-secret"},
        resp_headers={"Set-Cookie": "s=set-secret"},
    ))


def test_no_secret_survives_anywhere():
    out = json.dumps(scrub_har(sample()))
    for secret in ("qs-", "pw-", "n-", "hdr-", "ck-", "set-", "obj-"):
        assert secret + "secret" not in out


def test_emails_are_masked():
    assert "a@b.co" not in json.dumps(scrub_har(sample()))


def test_ordinary_values_survive():
    out = json.dumps(scrub_har(sample()))
    assert "Ann" in out and "page=2" in out


def test_input_is_not_modified():
    h = sample()
    before = json.dumps(h)
    scrub_har(h)
    assert json.dumps(h) == before


def test_form_password_is_scrubbed():
    h = har(entry("POST", "http://app.local/login", form={"password": "pw-secret", "u": "x"},
                  resp={}))
    h["log"]["entries"][0]["request"]["postData"]["text"] = "password=pw-secret&u=x"
    out = json.dumps(scrub_har(h))
    assert "pw-secret" not in out and "u=x" in out


def test_unparseable_body_is_dropped_rather_than_leaked():
    h = har(entry("POST", "http://app.local/x", resp="oops token=t-secret"))
    assert "t-secret" not in json.dumps(scrub_har(h))


def test_spec_is_the_same_before_and_after_scrubbing():
    assert build_spec(sample(), name="a") == build_spec(scrub_har(sample()), name="a")


KEY = "a8Kd03jfLq92mZx7Rt5vWc1Yb6Nh4Pse"


def test_long_random_strings_are_redacted_whatever_the_field_is_called():
    h = har(entry("GET", f"http://app.local/portal/{KEY}", resp={
        "contact_key": KEY,
        "link": f"http://app.local/client/{KEY}",
        "product_key": "Widget 123",
        "uuid": "8b1f0c52-6a0e-4a57-9d3b-0f6f3f1d2c11",
        "slug": "a-long-readable-slug-without-any-digits",
    }))
    out = json.dumps(scrub_har(h))
    assert KEY not in out
    for kept in ("Widget 123", "8b1f0c52-6a0e-4a57-9d3b-0f6f3f1d2c11", "a-long-readable-slug"):
        assert kept in out


def test_entries_that_are_not_api_calls_are_dropped():
    h = har(entry("GET", "http://app.local/api/a", resp={}),
            entry("GET", "http://app.local/main.js", mime="text/javascript", resp="x"))
    assert len(scrub_har(h)["log"]["entries"]) == 1


def test_mongo_style_record_ids_are_not_mistaken_for_secrets():
    """Ghost and others use 24-digit hex ids that start with a timestamp. Hiding them would leave an
    agent with no way to name a record."""
    record = "6b335531a8d16a000125a6dd"
    assert redact({"id": record}) == {"id": record}
    assert redact({"api_key": record}) == {"api_key": "[redacted]"}
    for secret in ("f" * 12 + "1" * 12, record + "ab12", record.upper()):
        assert redact({"id": secret}) == {"id": "[redacted]"}
    clean = scrub_har(har(entry("GET", f"http://a.local/api/posts/{record}/", resp={"id": record})))
    assert clean["log"]["entries"][0]["request"]["url"].endswith(f"/{record}/")
