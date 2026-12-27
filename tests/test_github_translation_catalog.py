import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from bhf_web.app import app
from bhf_web.security import build_content_security_policy


ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "bhf_web/static/data/translations/github-english-translations.json"
CATALOG_ROUTE = "/static/data/translations/github-english-translations.json"
REVISION = "61622da8959f66266a977e50effd9534e9093384"
REPOSITORY_URL = "https://github.com/Beblia/Holy-Bible-XML-Format"
DISCLAIMER = (
    "PLAISIO supports XML imports but does not endorse, host, distribute, or provide "
    "support for third-party translation resources; users are responsible for obtaining "
    "translations lawfully."
)
CONFIRMATION = "I confirm that I have the right to use the translation I import on this device."
FOOTER = "Imported translations are stored on this device only."
AUDITED_ENGLISH_FILES = {
    "EnglishASVBible.xml",
    "EnglishAmplifiedBible.xml",
    "EnglishAmplifiedClassicBible.xml",
    "EnglishBereanBible.xml",
    "EnglishCSBBible.xml",
    "EnglishDarbyBible.xml",
    "EnglishEASYBible.xml",
    "EnglishERVBible.xml",
    "EnglishESVBible.xml",
    "EnglishGNTBible.xml",
    "EnglishGWBible.xml",
    "EnglishHCSBBible.xml",
    "EnglishKJBible.xml",
    "EnglishLSBBible.xml",
    "EnglishMEVBible.xml",
    "EnglishNASBBible.xml",
    "EnglishNASUBible.xml",
    "EnglishNETBible.xml",
    "EnglishNIRVBible.xml",
    "EnglishNIVBible.xml",
    "EnglishNKJBible.xml",
    "EnglishNLTBible.xml",
    "EnglishNRSVBible.xml",
    "EnglishPassionBible.xml",
    "EnglishRSVBible.xml",
    "EnglishTLBible.xml",
    "EnglishTyndale1537Bible.xml",
    "EnglishYLTBible.xml",
}
ELIGIBLE_IDS = {"asv", "bsb", "darby", "kjv", "tyn", "ylt"}
REQUIRED_FIELDS = (
    "id",
    "abbreviation",
    "name",
    "language",
    "language_code",
    "repository_url",
    "xml_url",
    "source_revision",
    "copyright",
    "import_eligibility",
    "eligibility_reason",
)


def _load_catalog() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def test_catalog_tracks_every_audited_english_xml_file():
    catalog = _load_catalog()
    assert catalog["schema_version"] == 1
    assert catalog["repository"]["url"] == REPOSITORY_URL
    assert catalog["repository"]["source_revision"] == REVISION
    assert catalog["repository"]["license_file_present"] is False
    entries = catalog["translations"]
    assert len(entries) == 28
    assert {entry["xml_filename"] for entry in entries} == AUDITED_ENGLISH_FILES


def test_catalog_entries_are_metadata_only_and_pinned_to_a_revision():
    source = CATALOG_PATH.read_text(encoding="utf-8")
    assert "<verse" not in source.lower()
    assert "<bible" not in source.lower()
    catalog = _load_catalog()
    seen_ids = set()
    for entry in catalog["translations"]:
        for field in REQUIRED_FIELDS:
            assert field in entry, f"{entry.get('id')} missing {field}"
        assert re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,31}", entry["id"]), entry["id"]
        assert entry["id"] not in seen_ids
        seen_ids.add(entry["id"])
        assert entry["language"] == "English"
        assert entry["language_code"] == "en"
        assert entry["source"] == "github"
        assert entry["third_party"] is True
        assert entry["repository_url"] == REPOSITORY_URL
        assert entry["source_revision"] == REVISION
        assert entry["xml_url"] == (
            f"https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/{REVISION}/"
            f"{entry['xml_filename']}"
        )
        assert entry["source_page_url"] == (
            f"{REPOSITORY_URL}/blob/{REVISION}/{entry['xml_filename']}"
        )
        assert entry["import_eligibility"] in {"eligible", "unverified"}
        assert entry["copyright"].strip()
        assert entry["eligibility_reason"].strip()
        assert "edition" in entry


def test_catalog_copy_matches_required_ui_text():
    catalog = _load_catalog()
    assert catalog["disclaimer"] == DISCLAIMER
    assert catalog["lawful_use_confirmation"] == CONFIRMATION
    assert catalog["footer"] == FOOTER
    assert catalog["third_party_label"] == "Source: GitHub · Third-party resource"


def test_catalog_retains_public_domain_verification_metadata():
    catalog = _load_catalog()
    eligible = {
        entry["id"]
        for entry in catalog["translations"]
        if entry["import_eligibility"] == "eligible"
    }
    assert eligible == ELIGIBLE_IDS
    for entry in catalog["translations"]:
        if entry["id"] in ELIGIBLE_IDS:
            assert "public domain" in entry["copyright"].lower()
            assert entry["expected_book_count"] == 66
            assert entry["expected_minimum_verse_count"] == 31000
            assert entry["expected_maximum_verse_count"] >= 31200
        else:
            assert entry["import_eligibility"] == "unverified"
            assert entry["eligibility_reason"].strip()
    for protected_id in ("niv", "esv", "csb", "nasb", "lsb", "nlt"):
        entry = next(item for item in catalog["translations"] if item["id"] == protected_id)
        assert entry["import_eligibility"] == "unverified"


def test_no_third_party_translation_xml_is_committed_with_the_catalog():
    folder = CATALOG_PATH.parent
    assert [path.name for path in folder.iterdir() if path.suffix.lower() == ".xml"] == []
    assert [path.name for path in folder.iterdir()] == [CATALOG_PATH.name]


def test_content_security_policy_allows_only_the_pinned_github_raw_origin():
    policy = build_content_security_policy()
    directives = {part.split(" ", 1)[0]: part for part in policy.split("; ")}
    connect_src = directives["connect-src"].split()
    assert "https://raw.githubusercontent.com" in connect_src
    assert "https://github.com" not in connect_src
    assert "*" not in connect_src


def test_static_route_serves_the_catalog_and_shell_loads_the_helper():
    client = TestClient(app)
    response = client.get(CATALOG_ROUTE)
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["translations"]) == 28

    index = client.get("/")
    assert index.status_code == 200
    body = index.text
    helper_position = body.find("github-translation-import.js")
    htmx_position = body.find("htmx-lite.js?v=20261226translations2")
    assert helper_position != -1 and htmx_position != -1
    assert helper_position < htmx_position
    htmx_source = (ROOT / "bhf_web/static/htmx-lite.js").read_text(encoding="utf-8")
    assert DISCLAIMER in htmx_source
    assert CONFIRMATION in htmx_source
    assert FOOTER in htmx_source
    assert 'importButton.textContent = "Import";' in htmx_source
    assert "Unverified source" not in htmx_source
    assert "Direct import is not enabled" not in htmx_source
