"""LX4 acceptance tests for translation-independent word alignment support."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from framework.lexical.renderings import (
    load_rendering_index,
    load_renderings_manifest,
    renderings_for_token,
    verify_renderings_archive,
)
from framework.lexical.repository import LexicalRepository
from framework.lexical.search import LexicalSearchError, LexicalSearchService
from framework.lexical.service import bundled_lexical_database_path

SENTINEL_PRIVATE_TEXT = "PRIVATE_SENTINEL_ALIGNMENT_TRANSLATION_TEXT_9f4c"
SENTINEL_PRIVATE_WORD = "PRIVATE_SENTINEL_ALIGNMENT_SELECTED_WORD_7b2d"


@pytest.fixture(scope="module")
def lexical_database_path() -> Path:
    path = Path(bundled_lexical_database_path())
    if not path.is_file():
        pytest.skip("Canonical lexical SQLite database is not available.")
    return path


@pytest.fixture(scope="module")
def service(lexical_database_path: Path):
    repository = LexicalRepository(lexical_database_path)
    search_service = LexicalSearchService(repository)
    try:
        yield search_service
    finally:
        search_service.close()


@pytest.fixture()
def client(lexical_database_path: Path, monkeypatch: pytest.MonkeyPatch):
    fastapi = pytest.importorskip("fastapi")
    testclient = pytest.importorskip("fastapi.testclient")
    from bhf_web.routes.lexicon import register_lexicon_routes

    monkeypatch.setenv("BHF_LEXICAL_DATABASE_PATH", str(lexical_database_path))
    app = fastapi.FastAPI()
    register_lexicon_routes(app)
    return testclient.TestClient(app)


def test_rendering_sidecar_manifest_licensing_and_archive_integrity():
    manifest = load_renderings_manifest()
    archive_path = Path("framework/lexical/database/renderings.json.gz")
    assert archive_path.is_file()
    raw = archive_path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["archive"]["sha256"]
    assert len(raw) == manifest["archive"]["bytes"]
    assert verify_renderings_archive() is True
    assert manifest["counts"]["entries"] == 14298
    assert manifest["counts"]["with_renderings"] == 14048
    assert manifest["counts"]["without_renderings"] == 250
    assert manifest["sources"][0]["revision"] == "21c9add13bc727d3a951361778e97e3ff7afd1ce"
    assert manifest["sources"][0]["license"] == "CC BY 4.0"
    assert manifest["sources"][0]["attribution"]
    assert manifest["sources"][1]["revision"] == "0acd2f251c2d35ff8db2dece4e0593979d3ac223"
    assert "Public Domain" in manifest["sources"][1]["license"]
    assert manifest["sources"][1]["attribution"]
    assert "not a per-translation token alignment" in manifest["purpose"]
    assert "AI" not in manifest["purpose"]


def test_verified_source_renderings_cover_required_lexical_identities():
    index = load_rendering_index()
    expected = {
        "H7225": "beginning",
        "H1254": "create",
        "H2617": "lovingkindness",
        "H4430": "king",
        "G3056": "word",
        "G3439": "only begotten",
        "G1325": "give",
        "G1520": "one",
        "G3588": "the",
    }
    for strongs, rendering in expected.items():
        assert rendering in renderings_for_token(strongs, index=index)["renderings"], strongs
    assert "one" not in index["G1519"]["renderings"]
    assert "loving kindness" in index["H2617"]["renderings"]
    assert "mercy" in index["H2617"]["renderings"]


def test_verse_tokens_genesis_1_1_and_psalm_23_6_preserve_token_identity(service):
    genesis = service.verse_tokens("Genesis", 1, 1)
    assert genesis["versification"]["status"] == "mapped"
    assert genesis["versification"]["can_align"] is True
    assert genesis["token_count"] == 7
    assert len(genesis["tokens"]) == 7
    first = genesis["tokens"][0]
    assert first["strongs_number"] == "H7225"
    assert first["language"] == "hebrew"
    assert first["position"] == 1
    assert "beginning" in first["renderings"]
    assert first["morphology"]["prefixes"]
    second = genesis["tokens"][1]
    assert second["strongs_number"] == "H1254"
    assert second["morphology_code"] == "HVqp3ms"
    assert "create" in second["renderings"]
    assert genesis["alignment"]["mode"] == "translation_independent_client_side"
    assert genesis["alignment"]["verified_edition_mappings"] == []
    assert genesis["sources"]

    psalm = service.verse_tokens("Psalms", 23, 6)
    hesed = [token for token in psalm["tokens"] if token["strongs_number"] == "H2617"]
    assert len(hesed) == 1
    assert hesed[0]["position"] == 3
    assert "mercy" in hesed[0]["renderings"]
    assert "lovingkindness" in hesed[0]["renderings"]


def test_verse_tokens_psalm_51_merged_versification_is_explicit(service):
    merged = service.verse_tokens("Psalms", 51, 1)
    assert merged["versification"]["status"] == "merged"
    assert merged["versification"]["can_align"] is True
    assert merged["versification"]["notice"]
    assert "versification" in merged["versification"]["notice"].lower()
    token_verses = {token["token_verse"] for token in merged["tokens"]}
    assert {2, 3}.issubset(token_verses)
    assert any(
        mapping["token_chapter"] == 51 and mapping["token_verse"] == 3
        for mapping in merged["versification"]["mappings"]
    )
    psalm_51_3 = service.verse_tokens("Psalms", 51, 3)
    assert psalm_51_3["tokens"]
    assert psalm_51_3["versification"]["mappings"][0]["token_reference"] == "Psalms 51:5"
    assert any(token["token_verse"] == 5 for token in psalm_51_3["tokens"])


def test_verse_tokens_daniel_aramaic_and_john_repeated_identities(service):
    daniel = service.verse_tokens("Daniel", 2, 4)
    aramaic = [token for token in daniel["tokens"] if token["strongs_number"] == "H4430"]
    assert aramaic and aramaic[0]["language"] == "aramaic"
    assert aramaic[0]["morphology"]["part_of_speech"] == "noun"
    assert "king" in aramaic[0]["renderings"]

    john_1_1 = service.verse_tokens("John", 1, 1)
    logos = [token for token in john_1_1["tokens"] if token["strongs_number"] == "G3056"]
    assert [token["position"] for token in logos] == [5, 8, 17]
    assert all(token["language"] == "greek" for token in logos)
    theos = [token for token in john_1_1["tokens"] if token["strongs_number"] == "G2316"]
    assert [token["position"] for token in theos] == [12, 14]

    john_1_3 = service.verse_tokens("John", 1, 3)
    strongs = {token["strongs_number"] for token in john_1_3["tokens"]}
    assert "G1520" in strongs
    assert "G1519" not in strongs
    g1520 = next(token for token in john_1_3["tokens"] if token["strongs_number"] == "G1520")
    assert g1520["lemma"] == "εἷς"
    assert g1520["position"] == 10


def test_verse_tokens_john_3_16_articles_and_lexical_metadata(service):
    john = service.verse_tokens("John", 3, 16)
    only_begotten = next(token for token in john["tokens"] if token["strongs_number"] == "G3439")
    assert "only begotten" in only_begotten["renderings"]
    gave = next(token for token in john["tokens"] if token["strongs_number"] == "G1325")
    assert "give" in gave["renderings"]
    articles = [token for token in john["tokens"] if token["strongs_number"] == "G3588"]
    assert len(articles) == 5
    assert all(token["morphology"]["part_of_speech"] == "article" for token in articles)
    assert any(token["token_reference"] == "John 3:16" for token in john["tokens"])
    assert any(token.get("definition") or token.get("short_definition") for token in john["tokens"])


def test_verse_tokens_unmapped_verses_and_edition_gaps_are_explicit(service):
    gap = service.verse_tokens("John", 7, 53)
    assert gap["versification"]["status"] == "edition_gap"
    assert gap["versification"]["can_align"] is False
    assert gap["tokens"] == []
    assert gap["token_count"] == 0
    assert "morphgnt" in (gap["versification"]["notice"] or "").lower()
    assert gap["versification"]["mappings"][0]["relationship"] == "no_equivalent"
    assert gap["versification"]["mappings"][0]["reason"].startswith("edition_gap:")
    with pytest.raises(LexicalSearchError) as exc_info:
        service.verse_tokens("Not-A-Book", 1, 1)
    assert exc_info.value.code == "invalid_book"
    with pytest.raises(LexicalSearchError) as invalid:
        service.verse_tokens("John", 0, 1)
    assert invalid.value.code == "invalid_reference"


def test_verse_tokens_are_bounded(service):
    bounded = service.verse_tokens("John", 3, 16, token_limit=3)
    assert len(bounded["tokens"]) == 3
    assert bounded["bounded"] == {"max_tokens": 3, "truncated": True}
    full = service.verse_tokens("John", 3, 16, token_limit=99999)
    assert len(full["tokens"]) <= 200
    assert full["bounded"]["max_tokens"] == 200
    for token in full["tokens"]:
        assert set(token).issuperset(
            {
                "position",
                "language",
                "surface_form",
                "lemma",
                "strongs_number",
                "morphology_code",
                "renderings",
            }
        )
        assert "translation_text" not in token
        assert "selected_text" not in token


def test_verse_tokens_endpoint_accepts_only_reference_and_is_cacheable(client):
    response = client.get(
        "/api/lexicon/verse-tokens",
        params={"book": "Genesis", "chapter": 1, "verse": 1},
    )
    assert response.status_code == 200
    assert "public" in response.headers["cache-control"]
    payload = response.json()
    assert payload["reference"] == "Genesis 1:1"
    assert payload["tokens"][0]["strongs_number"] == "H7225"
    assert "source renderings" in payload["alignment"]["note"].lower()
    assumption = payload["alignment"]["imported_translation_versification_assumption"]
    assert "Imported translations" in assumption
    assert "no verified versification mapping" in assumption
    assert "book order and verse numbers map directly" in assumption
    assert "not a verified edition mapping" in assumption
    assert "translation_text" not in payload
    assert "selected_text" not in payload

    missing = client.get("/api/lexicon/verse-tokens", params={"book": "Genesis", "chapter": 1})
    assert missing.status_code == 422
    invalid = client.get(
        "/api/lexicon/verse-tokens",
        params={"book": "Genesis", "chapter": 1, "verse": "not-a-verse"},
    )
    assert invalid.status_code == 422
    wrong_method = client.post(
        "/api/lexicon/verse-tokens",
        json={"book": "Genesis", "chapter": 1, "verse": 1, "selected_text": SENTINEL_PRIVATE_TEXT},
    )
    assert wrong_method.status_code == 405


def test_privacy_sentinels_never_echo_or_store_private_alignment_text(client):
    response = client.get(
        "/api/lexicon/verse-tokens",
        params={
            "book": "Genesis",
            "chapter": 1,
            "verse": 1,
            "selected_text": SENTINEL_PRIVATE_TEXT,
            "selected_word": SENTINEL_PRIVATE_WORD,
            "translation_text": SENTINEL_PRIVATE_TEXT,
            "query": SENTINEL_PRIVATE_WORD,
            "translation": "private-import-sentinel",
        },
    )
    assert response.status_code == 200
    body = response.text
    assert SENTINEL_PRIVATE_TEXT not in body
    assert SENTINEL_PRIVATE_WORD not in body
    assert "private-import-sentinel" not in body
    payload = response.json()
    assert set(payload) == {
        "reference",
        "requested_reference",
        "book",
        "chapter",
        "verse",
        "token_reference",
        "token_references",
        "versification",
        "tokens",
        "token_count",
        "bounded",
        "alignment",
        "sources",
    }
    assert "selected_text" not in body
    assert "selected_word" not in body
    assert "translation_text" not in body

    # The alignment payload is read-only and derived only from the LX2
    # database. No request-scoped storage or cache file may retain the sentinel.
    for path in (
        Path("framework/lexical/database/lexicon.sqlite"),
        Path("framework/lexical/database/renderings.json.gz"),
    ):
        if path.is_file():
            assert SENTINEL_PRIVATE_TEXT.encode() not in path.read_bytes()
            assert SENTINEL_PRIVATE_WORD.encode() not in path.read_bytes()


def test_lx4_fixture_matches_current_verified_payloads(service):
    fixture = json.loads(Path("tests/fixtures/lexicon_lx4_alignment.json").read_text(encoding="utf-8"))
    assert "synthetic" in fixture
    for reference in ("Genesis 1:1", "Psalms 51:1", "Daniel 2:4", "John 1:1", "John 1:3", "John 3:16", "John 7:53"):
        payload = fixture["cases"][reference]["payload"]
        assert payload["reference"] == reference
    genesis = fixture["cases"]["Genesis 1:1"]["payload"]
    assert genesis["token_count"] == len(genesis["tokens"]) == 7
    assert fixture["cases"]["John 7:53"]["payload"]["tokens"] == []
    assert fixture["cases"]["Psalms 51:1"]["payload"]["versification"]["status"] == "merged"
    assert fixture["synthetic"]["reordered"]["note"].startswith("Synthetic")
    current = service.verse_tokens("Genesis", 1, 1)
    assert [token["strongs_number"] for token in current["tokens"]] == [
        token["strongs_number"] for token in genesis["tokens"]
    ]
