"""LX3 acceptance tests for deterministic search, concordance, and Word Study."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from bhf_agent.lexicon import LexiconRepository as AgentLexiconRepository
from bhf_agent.lexicon import WordStudyService
from bhf_agent.study_actions import DeterministicStudyEngine, StudyActionRouter
from framework.canonical_library import CanonicalLibrary
from framework.lexical.repository import LexicalRepository
from framework.lexical.search import (
    LexicalSearchError,
    LexicalSearchService,
    LexicalUnavailableError,
)
from framework.lexical.service import bundled_lexical_database_path
from tests.canonical_library.helpers import make_object, write_library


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
def study_client(lexical_database_path: Path):
    fastapi = pytest.importorskip("fastapi")
    testclient = pytest.importorskip("fastapi.testclient")
    from bhf_web.routes.study import register_study_routes

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        write_library(tmp_path / "ckl", [make_object("john", "book", "John", ["Gospel of John"])])
        library = CanonicalLibrary(root=tmp_path / "ckl").load()
        word_study_service = WordStudyService(
            repository=AgentLexiconRepository(lexical_database_path)
        )
        router = StudyActionRouter(
            DeterministicStudyEngine(library, word_study_service=word_study_service)
        )
        app = fastapi.FastAPI()
        register_study_routes(
            app,
            study_db_path=str(tmp_path / "study.sqlite"),
            templates=None,
            study_action_router=router,
        )
        yield testclient.TestClient(app)


def test_strongs_search_normalizes_case_and_leading_zeros(service):
    lower = service.search("h01254")
    assert lower["normalized_strongs"] == "H1254"
    assert lower["total"] == 1
    assert lower["results"][0]["strongs_number"] == "H1254"
    assert lower["results"][0]["lemma"] == "בָּרָא"


def test_numeric_only_strongs_requires_language_filter(service):
    with pytest.raises(LexicalSearchError) as exc_info:
        service.search("02617")
    assert exc_info.value.code == "ambiguous_strongs_prefix"
    hebrew = service.search("02617", language="hebrew")
    assert hebrew["normalized_strongs"] == "H2617"
    assert hebrew["results"][0]["lemma"] == "חֶסֶד"
    with pytest.raises(LexicalSearchError) as mismatch:
        service.search("H2617", language="greek")
    assert mismatch.value.code == "language_mismatch"


def test_hebrew_lemma_pointed_unpointed_and_word_form_searches(service):
    pointed = service.search("בָּרָא")
    unpointed = service.search("ברא")
    assert pointed["total"] == 1 and unpointed["total"] == 1
    assert pointed["results"][0]["strongs_number"] == "H1254"
    assert unpointed["results"][0]["strongs_number"] == "H1254"
    word_form = service.search("בראתי")
    assert word_form["matched_on"] == "word_form"
    assert word_form["results"][0]["strongs_number"] == "H1254"


def test_hesed_and_checed_include_h2617_without_hiding_homographs(service):
    for query in ("hesed", "checed"):
        result = service.search(query)
        assert result["matched_on"] == "transliteration"
        strongs = [entry["strongs_number"] for entry in result["results"]]
        assert "H2617" in strongs
        assert "H2618" in strongs
        h2617 = next(entry for entry in result["results"] if entry["strongs_number"] == "H2617")
        assert h2617["lemma"] == "חֶסֶד"
        assert h2617["language"] == "hebrew"


def test_hebrew_lemma_keeps_distinct_homograph_entries(service):
    result = service.search("חֶסֶד")
    strongs = [entry["strongs_number"] for entry in result["results"]]
    assert strongs == ["H2616", "H2617", "H2618"]
    assert len(set(strongs)) == len(strongs)


def test_aramaic_entries_keep_language_classification_and_search(service):
    for strongs, lemma in (("H4430", "מֶלֶךְ"), ("H8140", "שְׁנָה"), ("H1169", "בְּעֵל")):
        result = service.search(strongs)
        assert result["total"] == 1
        entry = result["results"][0]
        assert entry["language"] == "aramaic"
        assert entry["lemma"] == lemma
        assert entry["strongs_number"] == strongs
    # Hebrew H4428 and Aramaic H4430 share spelling but stay separate identities.
    combined = service.search("מֶלֶךְ")
    languages = {
        (entry["strongs_number"], entry["language"])
        for entry in combined["results"]
        if entry["strongs_number"] in {"H4428", "H4430"}
    }
    assert ("H4428", "hebrew") in languages
    assert ("H4430", "aramaic") in languages


def test_greek_searches_by_lemma_accented_unaccented_transliteration_and_strongs(service):
    for query in ("λόγος", "λογος", "logos", "G3056"):
        result = service.search(query)
        strongs = [entry["strongs_number"] for entry in result["results"]]
        assert "G3056" in strongs, query
        g3056 = next(entry for entry in result["results"] if entry["strongs_number"] == "G3056")
        assert g3056["language"] == "greek"
        assert g3056["lemma"] == "λόγος"


def test_g1520_and_g1519_remain_distinct(service):
    g1520 = service.search("G1520")
    g1519 = service.search("G1519")
    assert g1520["results"][0]["lemma"] == "εἷς"
    assert g1519["results"][0]["lemma"] == "εἰς"
    assert g1520["results"][0]["id"] != g1519["results"][0]["id"]
    unaccented_epsilon = service.search("εισ")
    strongs = [entry["strongs_number"] for entry in unaccented_epsilon["results"]]
    assert "G1520" in strongs and "G1519" in strongs


def test_invalid_empty_and_no_result_searches(service):
    for invalid in ("", "   "):
        with pytest.raises(LexicalSearchError):
            service.search(invalid)
    with pytest.raises(LexicalSearchError):
        service.search("H2617", language="latin")
    with pytest.raises(LexicalSearchError):
        service.search("H2617", page=0)
    with pytest.raises(LexicalSearchError):
        service.search("H2617", page_size=999)
    empty = service.search("zzzz-not-a-lexical-entry")
    assert empty["total"] == 0
    assert empty["results"] == []
    assert empty["has_next"] is False


def test_search_pagination_is_deterministic_and_bounded(service):
    full = service.search("אמר", language="hebrew", page_size=2)
    assert full["page_size"] == 2
    assert full["total"] > 2
    assert full["total_pages"] == (full["total"] + 1) // 2
    pages = []
    page = 1
    while True:
        result = service.search("אמר", language="hebrew", page=page, page_size=2)
        assert len(result["results"]) <= 2
        pages.append([entry["id"] for entry in result["results"]])
        if not result["has_next"]:
            break
        page += 1
    flattened = [identifier for chunk in pages for identifier in chunk]
    assert len(flattened) == full["total"]
    assert len(flattened) == len(set(flattened))
    repeated = service.search("אמר", language="hebrew", page=1, page_size=2)
    assert [entry["id"] for entry in repeated["results"]] == pages[0]


def test_entry_detail_separates_identity_homographs_gaps_and_provenance(service):
    detail = service.entry_detail(language="hebrew", strongs="H2603")
    identity = detail["primary_identity"]
    assert identity["strongs_number"] == "H2603"
    assert identity["language"] == "hebrew"
    assert identity["lemma"] == "חָנַן"
    assert detail["definitions"]["source_provided"] is True
    assert detail["provenance"]["source"] == "Open Scriptures Hebrew Lexicon"
    assert detail["provenance"]["license"] == "CC BY 4.0"
    assert detail["provenance"]["attribution"]
    assert detail["attested_word_forms"]["items"]
    assert detail["concordance"]["total"] == 79
    assert detail["ckl_word_studies"] == []
    assert detail["cautions"]
    homograph_strongs = {
        row["strongs_number"] for row in detail["alternative_entries"]["homographs"]
    }
    assert "H2605" in homograph_strongs
    assert "H2603" not in homograph_strongs
    # H2604 is an Aramaic identity with the same unpointed consonants. Search
    # returns Hebrew H2603 and Aramaic H2604 as separate entries; they are not
    # collapsed into H2603's Hebrew entry definitions.
    aramaic_search = service.search("חנן")
    identities = {
        (entry["strongs_number"], entry["language"])
        for entry in aramaic_search["results"]
    }
    assert ("H2603", "hebrew") in identities
    assert ("H2604", "aramaic") in identities
    assert all(
        entry["language"] == "hebrew"
        for entry in detail["alternative_entries"]["homographs"]
    )
    assert detail["source_gaps"]["missing_entry_fields"]


def test_entry_detail_homographs_for_h2617_are_not_merged_definitions(service):
    detail = service.entry_detail(language="hebrew", strongs="H2617")
    homographs = {
        (row["strongs_number"], row["language"])
        for row in detail["alternative_entries"]["homographs"]
    }
    assert ("H2616", "hebrew") in homographs
    assert ("H2618", "hebrew") in homographs
    assert all(row["strongs_number"] != "H2617" for row in detail["alternative_entries"]["homographs"])


def test_entry_detail_exposes_accepted_and_rejected_mapping_classifications(service):
    rejected = service.entry_detail(language="greek", strongs="G2568")
    rows = rejected["mapping_classifications"]
    assert rows
    assert any(row["compatibility"] == "rejected" for row in rows)
    assert all(row["classification"] == "unclassified_lemma_mismatch" for row in rows)
    mixed = service.entry_detail(language="greek", strongs="G925")
    compatibilities = {row["compatibility"] for row in mixed["mapping_classifications"]}
    assert compatibilities == {"accepted", "rejected"}
    # Rejected rows stay visible as warnings but are not assigned to the token.
    concordance = service.concordance(language="greek", strongs="G925")
    assert concordance["total"] == 1
    assert concordance["occurrences"][0]["resolution_status"] == "resolved"
    assert concordance["occurrences"][0]["resolution_reason"] == "lemma_convention:prefixed_variant"


def test_concordance_gold_occurrences_are_keyed_by_identity(service):
    cases = [
        ("hebrew", "H1254", "Genesis", 1, 1, 2, "בָּרָ֣א", "mapped", True),
        ("hebrew", "H2617", "Psalms", 23, 6, 3, "וָ/חֶ֣סֶד", "mapped", True),
        ("hebrew", "H2603", "Psalms", 51, 3, 1, "חָנֵּ֣/נִי", "merged", True),
        ("aramaic", "H4430", "Daniel", 2, 4, 5, "מַלְכָּ/א֙", "mapped", True),
        ("aramaic", "H8140", "Daniel", 7, 1, 1, "בִּ/שְׁנַ֣ת", "mapped", True),
        ("aramaic", "H1169", "Ezra", 4, 8, 2, "בְּעֵל", "mapped", True),
        ("greek", "G3056", "John", 1, 1, 5, "λόγος", "mapped", True),
        ("greek", "G1520", "John", 1, 3, 10, "ἕν", "mapped", True),
        ("greek", "G2316", "John", 3, 16, 5, "θεὸς", "mapped", True),
        ("greek", "G5485", "Revelation", 22, 21, 2, "χάρις", "mapped", True),
    ]
    for language, strongs, book, chapter, verse, position, surface, status, can_navigate in cases:
        result = service.concordance(
            language=language, strongs=strongs, book=book, page_size=50
        )
        matches = [
            occurrence
            for occurrence in result["occurrences"]
            if occurrence["chapter"] == chapter
            and occurrence["verse"] == verse
            and occurrence["word_position"] == position
        ]
        assert matches, (language, strongs, book, chapter, verse, position)
        occurrence = matches[0]
        assert occurrence["surface_form"] == surface
        assert occurrence["strongs_number"] == strongs
        assert occurrence["language"] == language
        assert occurrence["lemma"]
        assert occurrence["morphology_code"] or occurrence["morphology"]
        assert occurrence["resolution_status"] == "resolved"
        assert occurrence["navigation"]["status"] == status
        assert occurrence["navigation"]["can_navigate"] is can_navigate


def test_g1520_and_g1519_concordances_do_not_mix_identities(service):
    g1520 = service.concordance(language="greek", strongs="G1520", book="John")
    g1519 = service.concordance(language="greek", strongs="G1519", book="John")
    assert any(
        occurrence["chapter"] == 1 and occurrence["verse"] == 3
        for occurrence in g1520["occurrences"]
    )
    assert all(occurrence["strongs_number"] == "G1520" for occurrence in g1520["occurrences"])
    assert all(occurrence["strongs_number"] == "G1519" for occurrence in g1519["occurrences"])
    assert all(occurrence["language"] == "greek" for occurrence in g1519["occurrences"])
    assert "G1520" not in {occurrence["strongs_number"] for occurrence in g1519["occurrences"]}


def test_concordance_navigation_handles_merged_split_ambiguous_and_token_only(service):
    merged = service.concordance(
        language="hebrew", strongs="H2603", book="Psalms", page_size=50
    )
    psalms_51 = next(
        occurrence
        for occurrence in merged["occurrences"]
        if occurrence["chapter"] == 51 and occurrence["verse"] == 3
    )
    navigation = psalms_51["navigation"]
    assert navigation["status"] == "merged"
    assert navigation["can_navigate"] is True
    assert navigation["primary_english_reference"]["reference"] == "Psalms 51:1"
    assert navigation["token_reference"] == "Psalms 51:3"
    assert "merged" in navigation["notice"]

    split = service.concordance(
        language="hebrew", strongs="H589", book="Psalms", page_size=50
    )
    split_occ = next(
        occurrence
        for occurrence in split["occurrences"]
        if occurrence["chapter"] == 13 and occurrence["verse"] == 6
    )
    assert split_occ["navigation"]["status"] == "split"
    assert split_occ["navigation"]["can_navigate"] is False
    assert split_occ["navigation"]["primary_english_reference"] is None
    assert {ref["reference"] for ref in split_occ["navigation"]["english_references"]} == {
        "Psalms 13:5",
        "Psalms 13:6",
    }

    ambiguous = service.concordance(
        language="hebrew", strongs="H4390", book="1 Kings", page_size=50
    )
    ambiguous_occ = next(
        occurrence
        for occurrence in ambiguous["occurrences"]
        if occurrence["chapter"] == 18 and occurrence["verse"] == 34
    )
    assert ambiguous_occ["navigation"]["status"] == "ambiguous"
    assert ambiguous_occ["navigation"]["can_navigate"] is False
    assert ambiguous_occ["navigation"]["primary_english_reference"] is None
    assert "partial_versification" in ambiguous_occ["navigation"]["notice"]

    token_only = service.concordance(
        language="hebrew", strongs="H6186", book="1 Kings", page_size=50
    )
    token_only_occ = next(
        occurrence
        for occurrence in token_only["occurrences"]
        if occurrence["chapter"] == 18 and occurrence["verse"] == 33
    )
    assert token_only_occ["navigation"]["status"] == "token_only"
    assert token_only_occ["navigation"]["can_navigate"] is False


def test_versification_mapping_statuses_cover_all_explicit_cases(service):
    expected = {
        ("John", 7, 53): ("edition_gap", False, "coverage gap"),
        ("Acts", 8, 37): ("no_equivalent", False, "no equivalent English verse"),
        ("1 Kings", 22, 44): ("partial", False, "partial English versification mapping"),
        ("1 Kings", 18, 34): ("ambiguous", False, "ambiguous versification mapping"),
        ("1 Kings", 18, 33): ("token_only", False, "token-only reference"),
        ("Psalms", 13, 6): ("split", False, "more than one English verse"),
        ("Psalms", 51, 3): ("merged", True, "merged into Psalms 51:1"),
        ("Psalms", 23, 6): ("mapped", True, ""),
    }
    for (book, chapter, verse), (status, can_navigate, notice_fragment) in expected.items():
        navigation = service._token_navigation(book, chapter, verse)
        assert navigation["status"] == status, (book, chapter, verse)
        assert navigation["can_navigate"] is can_navigate
        assert navigation["token_reference"] == f"{book} {chapter}:{verse}"
        if notice_fragment:
            assert notice_fragment in (navigation["notice"] or "")
        if can_navigate:
            assert navigation["primary_english_reference"]
        else:
            assert navigation["primary_english_reference"] is None


def test_concordance_filters_pagination_and_language_identity(service):
    all_hebrew = service.concordance(language="hebrew", strongs="H2617", page_size=25)
    old = service.concordance(
        language="hebrew", strongs="H2617", testament="old", page_size=25
    )
    new = service.concordance(
        language="hebrew", strongs="H2617", testament="new", page_size=25
    )
    assert all_hebrew["total"] == 251
    assert old["total"] + new["total"] == all_hebrew["total"]
    assert new["total"] == 0
    psalms = service.concordance(
        language="hebrew", strongs="H2617", book="Psalms", page_size=25
    )
    assert all(occurrence["book"] == "Psalms" for occurrence in psalms["occurrences"])
    assert psalms["total"] == 129
    with pytest.raises(LexicalSearchError):
        service.concordance(language="hebrew", strongs="H2617", testament="new", book="Psalms")
    # Deterministic, non-overlapping pagination.
    page_one = service.concordance(language="hebrew", strongs="H2617", page=1, page_size=25)
    page_two = service.concordance(language="hebrew", strongs="H2617", page=2, page_size=25)
    first_ids = {
        (occ["book"], occ["chapter"], occ["verse"], occ["word_position"])
        for occ in page_one["occurrences"]
    }
    second_ids = {
        (occ["book"], occ["chapter"], occ["verse"], occ["word_position"])
        for occ in page_two["occurrences"]
    }
    assert not (first_ids & second_ids)
    assert page_one["has_previous"] is False and page_one["has_next"] is True
    assert page_two["page"] == 2
    # Same Strong's spelling across language identities is not merged.
    with pytest.raises(LexicalSearchError):
        service.concordance(language="greek", strongs="H2617")


def test_unavailable_database_error():
    with tempfile.TemporaryDirectory() as tmp:
        missing = Path(tmp) / "missing.sqlite"
        repository = LexicalRepository(missing)
        unavailable = LexicalSearchService(repository)
        try:
            with pytest.raises(LexicalUnavailableError):
                unavailable.search("H2617")
        finally:
            unavailable.close()


def test_api_search_and_entry_endpoints_validate_and_paginate(client):
    ok = client.get("/api/lexicon/search", params={"q": "H2617"})
    assert ok.status_code == 200
    payload = ok.json()
    assert payload["total"] == 1
    assert payload["results"][0]["strongs_number"] == "H2617"

    ambiguous = client.get("/api/lexicon/search", params={"q": "02617"})
    assert ambiguous.status_code == 400
    assert ambiguous.json()["code"] == "ambiguous_strongs_prefix"

    mismatch = client.get("/api/lexicon/search", params={"q": "H2617", "language": "greek"})
    assert mismatch.status_code == 400
    assert mismatch.json()["code"] == "language_mismatch"

    invalid_size = client.get("/api/lexicon/search", params={"q": "H2617", "page_size": 500})
    assert invalid_size.status_code == 400
    assert invalid_size.json()["code"] == "invalid_pagination"

    entry = client.get("/api/lexicon/entry", params={"language": "hebrew", "strongs": "H2603"})
    assert entry.status_code == 200
    assert entry.json()["primary_identity"]["strongs_number"] == "H2603"
    by_id = client.get("/api/lexicon/entries/2603")
    assert by_id.status_code == 200
    assert by_id.json()["primary_identity"]["strongs_number"] == "H2603"

    concordance = client.get(
        "/api/lexicon/concordance",
        params={"language": "greek", "strongs": "G1520", "book": "John", "page_size": 10},
    )
    assert concordance.status_code == 200
    body = concordance.json()
    assert body["language"] == "greek"
    assert body["strongs_number"] == "G1520"
    assert all(occ["strongs_number"] == "G1520" for occ in body["occurrences"])

    options = client.get("/api/lexicon/options")
    assert options.status_code == 200
    assert [item["value"] for item in options.json()["languages"]] == [
        "all", "hebrew", "aramaic", "greek"
    ]


def test_api_returns_unavailable_code_when_database_is_missing(tmp_path, monkeypatch):
    fastapi = pytest.importorskip("fastapi")
    testclient = pytest.importorskip("fastapi.testclient")
    from bhf_web.routes.lexicon import register_lexicon_routes

    monkeypatch.setenv("BHF_LEXICAL_DATABASE_PATH", str(tmp_path / "missing.sqlite"))
    app = fastapi.FastAPI()
    register_lexicon_routes(app)
    response = testclient.TestClient(app).get("/api/lexicon/search", params={"q": "H2617"})
    assert response.status_code == 503
    assert response.json()["code"] == "lexical_unavailable"


def test_api_concordance_input_errors(client):
    missing = client.get("/api/lexicon/concordance", params={"language": "hebrew"})
    assert missing.status_code == 400
    bad_book = client.get(
        "/api/lexicon/concordance",
        params={"language": "hebrew", "strongs": "H2617", "book": "Not a Book"},
    )
    assert bad_book.status_code == 400
    mismatch = client.get(
        "/api/lexicon/concordance",
        params={"language": "hebrew", "strongs": "H2617", "testament": "new", "book": "Psalms"},
    )
    assert mismatch.status_code == 400
    unknown_entry = client.get("/api/lexicon/entries/99999999")
    assert unknown_entry.status_code == 404


def test_original_language_token_study_resolves_psalm_51_token_and_homographs(study_client):
    response = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 3,
            "end_verse": 3,
            "token_book": "Psalms",
            "token_chapter": 51,
            "token_verse": 3,
            "original_language": True,
            "word_position": 1,
            "language": "hebrew",
            "source_translation": "KJV",
            "selected_text": "",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["metadata"]["word_study"]["status"] == "complete"
    study = data["metadata"]["word_study"]
    assert study["surface_form"] == "חָנֵּ֣/נִי"
    assert study["strongs_number"] == "H2603"
    assert study["lemma"] == "חָנַן"
    assert study["language"] == "hebrew"
    assert study["morphology"]
    assert study["lexical_range"]
    # H2603 stays the primary Hebrew entry; same-language homograph H2605 is
    # separate, and the Aramaic identity H2604 is never mixed into the primary.
    homographs = {
        (item.get("strongs_number"), item.get("language"))
        for item in study.get("homograph_entries", [])
    }
    assert ("H2603", "hebrew") not in homographs
    assert ("H2605", "hebrew") in homographs
    assert ("H2604", "aramaic") not in homographs
    primary_entries = {
        (item.get("strongs_number"), item.get("language"))
        for item in study.get("lexical_entries", [])
    }
    assert primary_entries == {("H2603", "hebrew")}


def test_original_language_picker_returns_token_fields_and_resolution_status(study_client):
    response = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 3,
            "end_verse": 3,
            "token_book": "Psalms",
            "token_chapter": 51,
            "token_verse": 3,
            "original_language": True,
            "source_translation": "KJV",
            "selected_text": "Psalms 51:3",
        },
    )
    assert response.status_code == 200
    study = response.json()["metadata"]["word_study"]
    assert study["status"] == "ambiguous"
    ambiguities = study["ambiguities"]
    assert len(ambiguities) == 7
    first = ambiguities[0]
    assert first["book"] == "Psalms"
    assert first["chapter"] == 51
    assert first["verse"] == 3
    assert first["position"] == 1
    assert first["surface_form"] == "חָנֵּ֣/נִי"
    assert first["transliteration"]
    assert first["strongs_number"] == "H2603"
    assert first["short_definition"]
    assert first["resolution_status"] == "resolved"
    assert first["morphology"]
    assert all(word["book"] and word["chapter"] and word["verse"] for word in ambiguities)


def test_original_language_study_privacy_ignores_device_text_and_translation(study_client):
    private_text = "PRIVATE DEVICE LOCAL IMPORTED TRANSLATION TEXT SHOULD NEVER BE ECHOED"
    response = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 3,
            "end_verse": 3,
            "token_book": "Psalms",
            "token_chapter": 51,
            "token_verse": 3,
            "original_language": True,
            "word_position": 1,
            "language": "hebrew",
            "source_translation": "PRIVATE-LOCAL-XML",
            "selected_text": private_text,
        },
    )
    assert response.status_code == 200
    body = response.text
    assert private_text not in body
    study = response.json()["metadata"]["word_study"]
    assert study["strongs_number"] == "H2603"
    assert not study.get("translation_text")


def test_greek_original_language_study_john_1_1_and_1_3_distinction(study_client):
    john_1_1 = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "John",
            "chapter": 1,
            "start_verse": 1,
            "end_verse": 1,
            "token_book": "John",
            "token_chapter": 1,
            "token_verse": 1,
            "original_language": True,
            "word_position": 5,
            "language": "greek",
            "source_translation": "KJV",
            "selected_text": "",
        },
    )
    assert john_1_1.status_code == 200
    logos = john_1_1.json()["metadata"]["word_study"]
    assert logos["status"] == "complete"
    assert logos["surface_form"] == "λόγος"
    assert logos["lemma"] == "λόγος"
    assert logos["strongs_number"] == "G3056"
    assert logos["language"] == "greek"
    assert logos["morphology"].get("part_of_speech") == "noun"

    john_1_3 = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "John",
            "chapter": 1,
            "start_verse": 3,
            "end_verse": 3,
            "token_book": "John",
            "token_chapter": 1,
            "token_verse": 3,
            "original_language": True,
            "word_position": 10,
            "language": "greek",
            "source_translation": "KJV",
            "selected_text": "",
        },
    )
    assert john_1_3.status_code == 200
    one = john_1_3.json()["metadata"]["word_study"]
    assert one["strongs_number"] == "G1520"
    assert one["surface_form"] == "ἕν"
    assert one["strongs_number"] != "G1519"


def test_english_psalm_51_1_merged_mapping_stays_explicit_and_token_remains_selectable(study_client):
    response = study_client.post(
        "/api/study/actions",
        json={
            "action": "word_study",
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 1,
            "end_verse": 1,
            "source_translation": "KJV",
            "selected_text": "Have mercy upon me, O God",
        },
    )
    assert response.status_code == 200
    study = response.json()["metadata"]["word_study"]
    assert study["status"] == "ambiguous"
    candidates = study["ambiguities"]
    references = {
        (word["chapter"], word["verse"]) for word in candidates
    }
    assert (51, 2) in references
    assert (51, 3) in references
    # Original-language tokens keep their own token reference; English verse
    # position is not used to infer the Hebrew token.
    token_51_3 = [word for word in candidates if word["chapter"] == 51 and word["verse"] == 3]
    assert token_51_3
    assert any(word["strongs_number"] == "H2603" for word in token_51_3)
