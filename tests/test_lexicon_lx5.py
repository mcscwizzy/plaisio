"""LX5 acceptance tests for contextual lexical depth from verified sources."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

import pytest

from framework.canonical_library.lexicon_morphology import explain_morphology
from framework.lexical.depth import (
    MAX_CONTEXTUAL_SENSES,
    MAX_RELATIONS,
    MAX_SENSES_PER_SOURCE,
    contextual_sense_payload,
    entry_depth_payload,
    morphology_payload,
)
from framework.lexical.repository import LexicalRepository
from framework.lexical.schema import SCHEMA_VERSION, ensure_lexical_schema
from framework.lexical.search import LexicalSearchError, LexicalSearchService
from framework.lexical.service import bundled_lexical_database_path
from framework.lexical.tools.import_lexical_depth import (
    BDB_SOURCE_NAME,
    MORPH_SOURCE_NAME,
    TBESG_SOURCE_NAME,
    import_lexical_depth,
)
from framework.lexical.tools.logical_hash import compute_logical_hash
from framework.lexical.tools.validate_lexicon import validate_database

PROHIBITED_SOURCE_MARKERS = ("bdag", "halot", "twot", "nidntt")
PERMISSION_RESTRICTED_MARKERS = ("tbesh", "marble", "macula hebrew", "sdbh")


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


@pytest.fixture()
def connection(lexical_database_path: Path):
    conn = sqlite3.connect(f"file:{lexical_database_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def test_lx5_source_audit_records_licensing_provenance_and_exclusions(
    lexical_database_path, connection
):
    report = validate_database(lexical_database_path, strict=True)
    assert report["schema_version"] == SCHEMA_VERSION == 5
    assert report["source_provenance_complete"] is True
    assert report["sources"] == 14
    assert report["depth_provenance_incomplete"] == 0
    assert report["depth_rows_missing_source_metadata"] == 0
    assert report["prohibited_sources_imported"] == []
    assert report["permission_restricted_sources_imported"] == []
    assert report["depth_senses_missing_definition"] == 0
    assert report["depth_citations_invalid_reference"] == 0
    assert report["depth_orphaned_citations"] == 0
    assert report["depth_relations_missing_target"] == 0
    assert report["depth_morphology_missing_explanation"] == 0

    sources = {
        row["source"]: dict(row)
        for row in connection.execute("SELECT * FROM lexical_sources").fetchall()
    }
    for name in (BDB_SOURCE_NAME, TBESG_SOURCE_NAME, MORPH_SOURCE_NAME):
        assert name in sources, name
        source = sources[name]
        assert source["license"] == "CC BY 4.0"
        assert source["license_url"] == "https://creativecommons.org/licenses/by/4.0/"
        assert source["attribution"]
        assert source["redistribution_status"]
        assert re.fullmatch(r"[0-9a-f]{40}", source["revision"])
        assert re.fullmatch(r"[0-9a-f]{64}", source["content_hash"])
        assert source["source_url"].startswith("https://github.com/")
    assert sources[BDB_SOURCE_NAME]["revision"] == "21c9add13bc727d3a951361778e97e3ff7afd1ce"
    assert sources[TBESG_SOURCE_NAME]["revision"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
    assert sources[MORPH_SOURCE_NAME]["revision"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
    for name in sources:
        lowered = name.lower()
        assert not any(marker in lowered for marker in PROHIBITED_SOURCE_MARKERS)
        assert not any(marker in lowered for marker in PERMISSION_RESTRICTED_MARKERS)

    decisions = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM lexical_source_decisions ORDER BY source"
        ).fetchall()
    ]
    accepted = [row for row in decisions if row["decision"] == "accepted"]
    excluded = [row for row in decisions if row["decision"] == "excluded"]
    assert accepted and excluded
    accepted_blob = " ".join(row["source"] for row in accepted).lower()
    excluded_blob = " ".join(row["source"] for row in excluded).lower()
    assert "tbesh" in excluded_blob
    assert "marble" in excluded_blob or "semantic" in excluded_blob
    assert "macula hebrew" in excluded_blob or "sdbh" in excluded_blob
    assert "bdag" in excluded_blob and "halot" in excluded_blob
    assert "tbesh" not in accepted_blob
    for row in decisions:
        assert row["revision"]
        assert row["license"]
        assert row["reason"]

    # Database text must not import proprietary dictionary content.
    for table, column in (
        ("lexical_expanded_entries", "definition"),
        ("lexical_senses", "definition"),
    ):
        for row in connection.execute(f"SELECT {column} FROM {table}").fetchall():
            text = str(row[0] or "").lower()
            assert not any(
                term in text
                for term in ("bdag", "halot", "nidntt", "کتاب", "theological wordbook")
            )


def test_lx5_manifest_archive_counts_and_logical_hash_match(lexical_database_path):
    manifest = json.loads(
        Path("framework/lexical/database/lexicon.manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["schema_version"] == SCHEMA_VERSION == 5
    archive_path = Path("framework/lexical/database/lexicon.sqlite.gz")
    archive = archive_path.read_bytes()
    assert len(archive) == manifest["database"]["archive_bytes"]
    assert hashlib.sha256(archive).hexdigest() == manifest["database"]["archive_sha256"]
    expanded = lexical_database_path.read_bytes()
    if lexical_database_path.name == "lexicon.sqlite":
        assert len(expanded) == manifest["database"]["expanded_bytes"]
        assert hashlib.sha256(expanded).hexdigest() == manifest["database"]["expanded_sha256"]

    # The packaged archive expands to a database with the same logical identity.
    with gzip.open(archive_path, "rb") as handle:
        expanded_from_archive = handle.read()
    assert hashlib.sha256(expanded_from_archive).hexdigest() == manifest["database"]["expanded_sha256"]
    assert manifest["database"]["gzip_mtime"] == 0

    logical = compute_logical_hash(lexical_database_path)
    assert logical["schema_version"] == 5
    assert logical["logical_sha256"] == manifest["logical_sha256"]
    assert manifest["counts"]["lexical_entries"] == 14_197
    assert manifest["counts"]["lexical_expanded_entries"] == 14_947
    assert manifest["counts"]["lexical_senses"] == 27_170
    assert manifest["counts"]["lexical_sense_citations"] == 54_442
    assert manifest["counts"]["lexical_relations"] == 23_934
    assert manifest["counts"]["lexical_semantic_domains"] == 0
    assert manifest["counts"]["lexical_morphology_explanations"] == 2_385
    assert manifest["counts"]["lexical_source_decisions"] == 12
    assert manifest["semantic_domains"]["rows"] == 0
    assert "permission" in manifest["semantic_domains"]["reason"].lower()
    assert manifest["pinned_sources"]["STEPBible TBESG"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
    assert manifest["pinned_sources"]["STEPBible TEHMC/TEGMC"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
    excluded_sources = " ".join(item["source"] for item in manifest["excluded_sources"]).lower()
    assert "tbesh" in excluded_sources
    assert "semantic" in excluded_sources
    assert "bdag" in excluded_sources

    conn = sqlite3.connect(lexical_database_path)
    try:
        assert conn.execute("SELECT value FROM lexical_metadata WHERE key = 'dataset_logical_sha256'").fetchone()[0] == manifest["logical_sha256"]
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("language", "strongs", "lemma", "min_senses", "expected_sources"),
    [
        ("hebrew", "H2617", "חֶסֶד", 5, {BDB_SOURCE_NAME}),
        ("hebrew", "H430", "אֱלֹהִים", 10, {BDB_SOURCE_NAME}),
        ("hebrew", "H1254", "בָּרָא", 8, {BDB_SOURCE_NAME}),
        ("aramaic", "H4430", "מֶלֶךְ", 1, {BDB_SOURCE_NAME}),
        ("greek", "G3056", "λόγος", 12, {TBESG_SOURCE_NAME}),
        ("greek", "G26", "ἀγάπη", 5, {TBESG_SOURCE_NAME}),
        ("greek", "G4151", "πνεῦμα", 10, {TBESG_SOURCE_NAME}),
        ("greek", "G1519", "εἰς", 12, {TBESG_SOURCE_NAME}),
        ("greek", "G1520", "εἷς", 5, {TBESG_SOURCE_NAME}),
    ],
)
def test_lx5_gold_fixture_entries_have_expanded_source_depth(
    service, language, strongs, lemma, min_senses, expected_sources
):
    detail = service.entry_detail(language=language, strongs=strongs)
    identity = detail["primary_identity"]
    assert identity["language"] == language
    assert identity["strongs_number"] == strongs
    assert unicodedata.normalize("NFC", identity["lemma"]) == unicodedata.normalize("NFC", lemma)
    depth = detail["expanded_depth"]
    assert depth["status"] == "expanded"
    assert depth["display_status"] == "Expanded scholarly lexical data"
    assert depth["notice"]
    entries = depth["expanded_entries"]
    assert entries
    assert expected_sources.issubset({entry["source"] for entry in entries})
    total_senses = sum(entry["senses_total"] for entry in entries)
    assert total_senses >= min_senses
    for entry in entries:
        assert entry["senses"] or entry["senses_total"] == 0
        assert entry["definition"] or entry["short_gloss"]
        assert entry["provenance"]["license"] == "CC BY 4.0"
        assert entry["provenance"]["attribution"]
        if entry["source"] == BDB_SOURCE_NAME:
            assert entry["provenance"]["revision"] == "21c9add13bc727d3a951361778e97e3ff7afd1ce"
        else:
            assert entry["source"] == TBESG_SOURCE_NAME
            assert entry["provenance"]["revision"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"
        assert len(entry["senses"]) <= MAX_SENSES_PER_SOURCE
    assert depth["semantic_ranges"]["status"] == "source_senses"
    assert depth["semantic_domains"]["status"] == "not_available"
    assert depth["semantic_domains"]["items"] == []
    assert "license-cleared" in depth["semantic_domains"]["note"]
    relations = depth["relations"]
    assert len(relations["items"]) <= MAX_RELATIONS
    assert "does not determine" in relations["note"]
    assert depth["contextual_sense"]["status"] == "no_reference"
    assert depth["guardrails"]
    assert identity["language_label"] == {
        "hebrew": "Hebrew",
        "aramaic": "Aramaic",
        "greek": "Greek",
    }[language]


def test_lx5_gold_fixture_homographs_roots_and_strongs_distinctions(service):
    hesed = service.entry_detail(language="hebrew", strongs="H2617")
    hesed_labels = [entry["source_label"] for entry in hesed["expanded_depth"]["expanded_entries"]]
    assert any("BDB I" in label for label in hesed_labels)
    assert any("BDB II" in label for label in hesed_labels)
    assert any(
        "shame" in " ".join([entry["short_gloss"], entry["definition"]]).lower()
        for entry in hesed["expanded_depth"]["expanded_entries"]
    )
    assert hesed["expanded_depth"]["relations"]["items"]
    assert any(
        item["relation_type"] in {"root", "related_lemma"}
        for item in hesed["expanded_depth"]["relations"]["items"]
    )
    assert "does not determine" in hesed["expanded_depth"]["relations"]["note"]

    bara = service.entry_detail(language="hebrew", strongs="H1254")
    bara_labels = [entry["source_label"] for entry in bara["expanded_depth"]["expanded_entries"]]
    assert any("BDB I" in label for label in bara_labels)
    assert any("BDB II" in label for label in bara_labels)

    pneuma = service.entry_detail(language="greek", strongs="G4151")
    pneuma_entries = pneuma["expanded_depth"]["expanded_entries"]
    assert [entry["source_label"] for entry in pneuma_entries] == [
        "TBESG G4151G",
        "TBESG G4151H",
    ]

    eis = service.entry_detail(language="greek", strongs="G1519")
    heis = service.entry_detail(language="greek", strongs="G1520")
    assert eis["primary_identity"]["lemma"] == "εἰς"
    assert heis["primary_identity"]["lemma"] == "εἷς"
    eis_entry = eis["primary_identity"]["entry_id"]
    heis_entry = heis["primary_identity"]["entry_id"]
    assert eis_entry != heis_entry
    assert eis["expanded_depth"]["expanded_entries"][0]["source_entry_id"] == "G1519"
    assert heis["expanded_depth"]["expanded_entries"][0]["source_entry_id"] == "G1520"
    assert (
        eis["expanded_depth"]["expanded_entries"][0]["part_of_speech"]
        != heis["expanded_depth"]["expanded_entries"][0]["part_of_speech"]
    )


def test_lx5_contextual_sense_requires_citation_and_preserves_uncertainty(service, connection):
    without_reference = service.entry_detail(language="greek", strongs="G3056")
    assert without_reference["expanded_depth"]["contextual_sense"]["status"] == "no_reference"

    with_reference = service.entry_detail(
        language="greek", strongs="G3056", book="John", chapter=1, verse=1
    )
    contextual = with_reference["expanded_depth"]["contextual_sense"]
    assert contextual["status"] == "attested"
    assert contextual["uncertain"] is False
    assert contextual["reference"]["reference"] == "John 1:1"
    assert len(contextual["items"]) == 1
    item = contextual["items"][0]
    assert item["source"] == TBESG_SOURCE_NAME
    assert item["sense_number"] == "III"
    assert "Word" in item["definition"] or "Logos" in item["definition"]
    assert item["source_reference"].startswith("Jhn.1.1")
    assert item["license"] == "CC BY 4.0"
    assert item["attribution"]
    assert "explicitly cites this verse" in contextual["note"]

    uncertain = service.entry_detail(
        language="greek", strongs="G4151", book="John", chapter=3, verse=8
    )["expanded_depth"]["contextual_sense"]
    assert uncertain["status"] == "multiple_attested"
    assert uncertain["uncertain"] is True
    assert uncertain["uncertainty_note"]
    assert len(uncertain["items"]) == 2
    assert {entry["expanded_entry_id"] for entry in uncertain["items"]} == {
        "tbesg:G4151G:G4151",
        "tbesg:G4151H:G4151",
    }

    one = service.entry_detail(
        language="greek", strongs="G1520", book="John", chapter=1, verse=3
    )["expanded_depth"]["contextual_sense"]
    assert one["status"] == "attested"
    assert one["items"][0]["sense_number"] == "2.a"

    # Absence of a source citation is explicit and is not inferred from English
    # wording or from a lexical entry's general gloss range.
    for language, strongs, book, chapter, verse in (
        ("hebrew", "H2617", "Psalms", 23, 6),
        ("hebrew", "H430", "Genesis", 1, 1),
        ("hebrew", "H1254", "Genesis", 1, 1),
        ("aramaic", "H4430", "Daniel", 2, 4),
        ("greek", "G26", "1 Corinthians", 13, 4),
        ("greek", "G1519", "John", 1, 3),
    ):
        detail = service.entry_detail(
            language=language,
            strongs=strongs,
            book=book,
            chapter=chapter,
            verse=verse,
        )
        contextual = detail["expanded_depth"]["contextual_sense"]
        assert contextual["status"] == "not_attested", (strongs, book, chapter, verse)
        assert contextual["items"] == []
        assert contextual["uncertain"] is False
        assert "No citation does not mean" in contextual["note"]

    with pytest.raises(LexicalSearchError) as partial:
        service.entry_detail(language="greek", strongs="G3056", book="John", chapter=1)
    assert partial.value.code == "invalid_reference"
    with pytest.raises(LexicalSearchError):
        service.entry_detail(
            language="greek", strongs="G3056", book="John", chapter=1, verse=0
        )

    raw = entry_depth_payload(
        connection, "greek", "G4151", book="John", chapter=3, verse=8
    )
    bounded = contextual_sense_payload(
        connection, "greek", "G4151", "John", 3, 8, limit=1
    )
    assert bounded["truncated"] is True
    assert len(bounded["items"]) == 1
    assert raw["contextual_sense"]["total"] == 2


def test_lx5_contextual_sense_routes_and_translation_independence(client, service):
    response = client.get(
        "/api/lexicon/entry",
        params={"language": "greek", "strongs": "G3056", "book": "John", "chapter": 1, "verse": 1},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["expanded_depth"]["contextual_sense"]["status"] == "attested"
    entry_id = data["entry"]["id"]
    by_id = client.get(
        f"/api/lexicon/entries/{entry_id}",
        params={"book": "John", "chapter": 1, "verse": 1},
    )
    assert by_id.status_code == 200
    assert by_id.json()["expanded_depth"]["contextual_sense"]["items"][0]["sense_number"] == "III"

    invalid = client.get(
        "/api/lexicon/entry",
        params={"language": "greek", "strongs": "G3056", "book": "John", "chapter": 1},
    )
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "invalid_reference"

    tokens = service.verse_tokens("John", 1, 1)
    logos = [token for token in tokens["tokens"] if token["strongs_number"] == "G3056"]
    assert len(logos) == 3
    for token in logos:
        assert token["morphology_explanation"]["plain_language"]
        assert token["morphology_explanation"]["scholarly_terms"]
        assert token["contextual_sense"]["status"] == "attested"
        assert token["contextual_sense"]["items"][0]["sense_number"] == "III"
        assert token["contextual_sense"]["total"] <= 4
        assert token["expanded_depth_available"] is True
    hesed_tokens = service.verse_tokens("Psalms", 23, 6)
    hesed = next(token for token in hesed_tokens["tokens"] if token["strongs_number"] == "H2617")
    assert hesed["contextual_sense"]["status"] == "not_attested"
    assert "morphology_explanation" in hesed
    assert "contextual_sense_note" in tokens["alignment"]

    # Verse-token API remains reference-only and read-only.
    token_response = client.get(
        "/api/lexicon/verse-tokens?book=John&chapter=1&verse=1"
    )
    assert token_response.status_code == 200
    body = token_response.text
    assert "selected_text" not in body and "translation_text" not in body
    assert "PRIVATE_SENTINEL" not in body
    post = client.post(
        "/api/lexicon/verse-tokens?book=John&chapter=1&verse=1",
        json={"selected_text": "PRIVATE_SENTINEL"},
    )
    assert post.status_code == 405


def test_lx5_entries_without_expanded_data_are_explicitly_strongs_gloss_only(service):
    search = service.search("H1723", language="hebrew")
    assert search["results"]
    result = search["results"][0]
    assert result["expanded_depth_available"] is False
    detail = service.entry_detail(language="hebrew", strongs="H1723")
    depth = detail["expanded_depth"]
    assert depth["status"] == "strongs_gloss_only"
    assert depth["display_status"] == "Strong's gloss only"
    assert "Only a Strong's gloss" in depth["notice"]
    assert depth["expanded_entries"] == []
    assert depth["semantic_ranges"]["status"] == "not_available"
    assert depth["semantic_domains"]["status"] == "not_available"
    assert depth["relations"]["total"] == 0
    assert depth["contextual_sense"]["status"] == "no_reference"
    # Base Strong's gloss remains available and unchanged.
    assert detail["definitions"]["source_provided"] is True


def test_lx5_plain_language_morphology_and_source_expansions(connection):
    hebrew = morphology_payload(connection, "hebrew", "HVqp3ms")
    assert "Qal" in hebrew["plain_language"]
    assert "perfect" in hebrew["plain_language"]
    assert "third person" in hebrew["plain_language"]
    assert hebrew["source_explanation"] and "Stem=Qal" in hebrew["source_explanation"]
    assert hebrew["source"] == MORPH_SOURCE_NAME
    assert hebrew["license"] == "CC BY 4.0"
    assert hebrew["attribution"] and hebrew["source_revision"] == "5de0a47f35f0fc13dfe1430d104e5db8a4285f9c"

    construct = morphology_payload(connection, "hebrew", "HNcmsc")
    assert "construct" in construct["plain_language"].lower()
    assert construct["scholarly_terms"]["state"] == "construct"

    aramaic = morphology_payload(connection, "aramaic", "ANcmsd/Td")
    assert "determined" in aramaic["plain_language"].lower()
    assert "attachment" in aramaic["plain_language"].lower() or "article" in aramaic["plain_language"].lower()

    greek = morphology_payload(connection, "greek", "N-NSM")
    assert "noun" in greek["plain_language"].lower()
    assert "nominative" in greek["plain_language"].lower()
    assert greek["source_explanation"] and "Case=Nominative" in greek["source_explanation"]
    greek_verb = morphology_payload(connection, "greek", "V-3XAI-S--")
    assert "perfect" in greek_verb["plain_language"].lower()
    assert "active" in greek_verb["plain_language"].lower()
    assert "indicative" in greek_verb["plain_language"].lower()
    assert greek_verb["scholarly_terms"]["person"] == "third"

    prefix = explain_morphology("hebrew", "HC/Ncmsa")
    assert "prefix" in prefix["plain_language"].lower()
    suffix = explain_morphology("hebrew", "HVqp3ms/Sp1cs")
    assert "suffix" in suffix["plain_language"].lower()
    unknown = morphology_payload(connection, "greek", "ZZZ")
    assert "not decoded" in unknown["plain_language"].lower()
    assert unknown["source_explanation"] is None


def test_lx5_ckl_links_require_explicit_lemma_or_strongs_references(
    lexical_database_path, connection
):
    # Existing reviewed CKL word-study records have empty word references, so
    # no research link is inferred from titles or keywords.
    real = LexicalSearchService(LexicalRepository(lexical_database_path))
    try:
        assert real.entry_detail(language="greek", strongs="G3056")["ckl_word_studies"] == []
        assert real.entry_detail(language="hebrew", strongs="H2617")["ckl_word_studies"] == []

        records = [
            {
                "id": "explicit-strongs",
                "title": "Explicit Strong's reference",
                "review_status": "approved",
                "content_status": "complete",
                "greek_words": [{"strongs_number": "G3056"}],
                "hebrew_words": [],
            },
            {
                "id": "explicit-lemma",
                "title": "Explicit Greek lemma reference",
                "review_status": "approved",
                "content_status": "complete",
                "greek_words": ["λόγος"],
                "hebrew_words": [],
            },
            {
                "id": "explicit-translit",
                "title": "Explicit transliteration reference",
                "review_status": "in_review",
                "content_status": "complete",
                "greek_words": ["logos"],
                "hebrew_words": [],
            },
            {
                "id": "explicit-hebrew",
                "title": "Explicit Hebrew lemma reference",
                "review_status": "approved",
                "content_status": "complete",
                "hebrew_words": ["חֶסֶד"],
                "greek_words": [],
            },
            {
                "id": "title-keyword-only",
                "title": "logos",
                "review_status": "approved",
                "content_status": "complete",
                "keywords": ["logos", "G3056", "λόγος"],
                "greek_words": [],
                "hebrew_words": [],
            },
            {
                "id": "unrelated-explicit",
                "title": "Unrelated",
                "review_status": "approved",
                "content_status": "complete",
                "greek_words": ["G26"],
                "hebrew_words": ["H430"],
            },
        ]
        linked = LexicalSearchService(
            LexicalRepository(lexical_database_path),
            ckl_word_study_provider=lambda: records,
        )
        try:
            greek_detail = linked.entry_detail(language="greek", strongs="G3056")
            links = greek_detail["ckl_word_studies"]
            assert {link["object_id"] for link in links} == {
                "explicit-strongs",
                "explicit-lemma",
                "explicit-translit",
            }
            assert "title-keyword-only" not in {link["object_id"] for link in links}
            assert "unrelated-explicit" not in {link["object_id"] for link in links}
            by_id = {link["object_id"]: link for link in links}
            assert by_id["explicit-strongs"]["matched_identifier_type"] == "strongs_number"
            assert by_id["explicit-lemma"]["matched_identifier_type"] == "lemma"
            assert by_id["explicit-translit"]["matched_identifier_type"] == "transliteration"
            assert all(link["explicit_reference_only"] is True for link in links)

            hebrew_links = linked.entry_detail(language="hebrew", strongs="H2617")["ckl_word_studies"]
            assert [link["object_id"] for link in hebrew_links] == ["explicit-hebrew"]
            assert hebrew_links[0]["matched_identifier_type"] == "lemma"
        finally:
            linked.close()
    finally:
        real.close()
    assert connection.execute("SELECT COUNT(*) FROM lexical_entries").fetchone()[0] > 0


def test_lx5_depth_importer_is_deterministic_idempotent_and_records_decisions(tmp_path: Path):
    database = tmp_path / "depth-fixture.sqlite"
    connection = sqlite3.connect(database)
    try:
        ensure_lexical_schema(connection)
        with connection:
            connection.execute(
                """
                INSERT INTO lexical_sources
                    (source, license, attribution, source_url, revision,
                     imported_at, source_file, license_url,
                     redistribution_status, content_hash, retrieved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "Open Scriptures Hebrew Lexicon",
                    "CC BY 4.0",
                    "Open Scriptures Hebrew Bible Project",
                    "https://github.com/openscriptures/HebrewLexicon",
                    "21c9add13bc727d3a951361778e97e3ff7afd1ce",
                    "2026-01-01T00:00:00+00:00",
                    "HebrewStrong.xml",
                    "https://creativecommons.org/licenses/by/4.0/",
                    "CC BY 4.0 attribution required",
                    "a" * 64,
                    "2026-01-01T00:00:00+00:00",
                ),
            )
            for entry_id, language, strongs, lemma in (
                (1, "hebrew", "H9901", "א"),
                (2, "hebrew", "H9902", "ב"),
                (3, "greek", "G990", "λόγος"),
            ):
                connection.execute(
                    """
                    INSERT INTO lexical_entries
                        (id, language, strongs_number, lemma, definition,
                         source, license, created_at, normalized_lemma,
                         normalized_lemma_exact)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry_id,
                        language,
                        strongs,
                        lemma,
                        "fixture definition",
                        "Open Scriptures Hebrew Lexicon",
                        "CC BY 4.0",
                        "2026-01-01T00:00:00+00:00",
                        strongs,
                        strongs,
                    ),
                )
    finally:
        connection.close()

    bdb_path = tmp_path / "BrownDriverBriggs.xml"
    bdb_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<lexicon>
  <entry id="h.root"><w>א</w><pos>n.m.</pos><def>root headword</def></entry>
  <entry id="h.child"><w>ב</w><pos>n.m.</pos><sense n="1"><def>child headword meaning</def><ref r="Ps.23.6"/></sense><sense n="2"><def>second meaning</def><ref r="Jhn.1.1"/></sense></entry>
</lexicon>
""",
        encoding="utf-8",
    )
    index_path = tmp_path / "LexicalIndex.xml"
    index_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<index>
  <part xml:lang="heb">
    <entry id="i.root"><w xlit="root">א</w><pos>n-m</pos><def>root gloss</def><xref bdb="h.root" strong="H9901" aug=""/><etym type="root" root="i.root"/></entry>
    <entry id="i.child"><w xlit="child">ב</w><pos>n-m</pos><def>child gloss</def><xref bdb="h.child" strong="H9902" aug="b"/><etym type="sub">i.root</etym></entry>
  </part>
</index>
""",
        encoding="utf-8",
    )
    tbesg_path = tmp_path / "TBESG.txt"
    tbesg_path.write_text(
        "notes line\n"
        "eStrong\tdStrong\tuStrong\tGreek\tTransliteration\tMorph\tGloss\tDefinition\n"
        "===============================================================================================================================\n"
        "G0990\tG0990 =\tG0990\tλόγος\tlogos\tG:N-M\tword\t<b>λόγος</b>, -ου, ὁ, <b>word</b>: __I <b>speech</b>: <ref='Jhn.1.1'>Jhn.1:1</ref>† <BR /> (AS)\n",
        encoding="utf-8",
    )
    tehmc_path = tmp_path / "TEHMC.txt"
    tehmc_path.write_text(
        "notes line\nCode\tExample in English\tMeaning\n====================\n"
        "HVqp3ms\tFunction=Verb ; Stem=Qal; Form=Perfect; Person=Third; Gender=Masculine; Number=Singular\n",
        encoding="utf-8",
    )
    tegmc_path = tmp_path / "TEGMC.txt"
    tegmc_path.write_text(
        "notes line\nCode\tExample in English\tMeaning\n====================\n"
        "N-NSM\tFunction=Noun; Case=Nominative; Number=Singular; Gender=Masculine\n",
        encoding="utf-8",
    )

    result = import_lexical_depth(
        database,
        bdb_path=bdb_path,
        lexical_index_path=index_path,
        tbesg_path=tbesg_path,
        tehmc_path=tehmc_path,
        tegmc_path=tegmc_path,
    )
    assert result["bdb"]["expanded_entries"] == 2
    assert result["tbesg"]["expanded_entries"] == 1
    assert result["morphology_explanations"] == 2
    assert result["source_decisions"] >= 10

    conn = sqlite3.connect(database)
    conn.row_factory = sqlite3.Row
    try:
        def snapshot():
            return {
                table: [
                    dict(row)
                    for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                ]
                for table in (
                    "lexical_expanded_entries",
                    "lexical_senses",
                    "lexical_sense_citations",
                    "lexical_relations",
                    "lexical_morphology_explanations",
                    "lexical_source_decisions",
                )
            }

        first = snapshot()
        ids = {row["id"] for row in first["lexical_expanded_entries"]}
        assert "bdb:h.child:hebrew:H9902" in ids
        assert "tbesg:G0990:G990" in ids
        assert any(
            row["relation_type"] in {"root", "related_lemma"}
            for row in first["lexical_relations"]
        )
        citation = first["lexical_sense_citations"][0]
        assert citation["book"] == "John" and citation["chapter"] == 1 and citation["verse"] == 1
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
        decisions = {
            row["source"]: row["decision"] for row in first["lexical_source_decisions"]
        }
        assert decisions["STEPBible TBESH"] == "excluded"
        assert decisions["MACULA Hebrew"] == "excluded"
        assert decisions["STEPBible TBESG"] == "accepted"

        # Re-importing the same pinned files produces identical depth IDs and
        # rows (timestamps in lexical_sources are intentionally refreshed).
        import_lexical_depth(
            database,
            bdb_path=bdb_path,
            lexical_index_path=index_path,
            tbesg_path=tbesg_path,
            tehmc_path=tehmc_path,
            tegmc_path=tegmc_path,
        )
        second = snapshot()
        assert second == first
        depth = entry_depth_payload(
            conn, "greek", "G990", book="John", chapter=1, verse=1
        )
        assert depth["contextual_sense"]["status"] == "attested"
        assert depth["contextual_sense"]["items"][0]["sense_number"] == "I"
        assert depth["semantic_domains"]["status"] == "not_available"
        hebrew = entry_depth_payload(conn, "hebrew", "H9902")
        assert hebrew["status"] == "expanded"
        assert len(hebrew["expanded_entries"]) == 1
        assert hebrew["relations"]["total"] >= 1
    finally:
        conn.close()
