"""LX6 acceptance tests for offline lexicon, data audit, and release readiness."""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from bhf_agent.lexicon.service import WordStudyService
from bhf_web import offline as offline_module
from framework.lexical.repository import LexicalRepository
from framework.lexical.search import LexicalSearchService
from framework.lexical.service import bundled_lexical_database_path
from framework.lexical.tools import build_offline_pack as pack_tool
from framework.lexical.tools.logical_hash import compute_logical_hash
from framework.lexical.tools.validate_lexicon import validate_database

PACK_ARTIFACT = Path("bhf_web/static/data/lexicon/lexicon-pack.json.gz")
PACK_MANIFEST = Path("bhf_web/static/data/lexicon/lexicon-pack.manifest.json")
BUDGET_BYTES = 10_000_000
EXPECTED_LOGICAL_SHA256 = "67b3b000bef50a0c687089dd1227c90c4978116b39d4b60006f28809c5029c77"
EXPECTED_PACK_VERSION = "lx6-67b3b000bef50a0c"
PRIVATE_SENTINELS = (
    "PRIVATE_SENTINEL_ALIGNMENT_TRANSLATION_TEXT_9f4c",
    "PRIVATE_SENTINEL_ALIGNMENT_SELECTED_WORD_7b2d",
)


@pytest.fixture(scope="module")
def lexical_database_path() -> Path:
    path = Path(bundled_lexical_database_path())
    if not path.is_file():
        pytest.skip("Canonical lexical SQLite database is not available.")
    return path


@pytest.fixture(scope="module")
def connection(lexical_database_path: Path):
    conn = sqlite3.connect(f"file:{lexical_database_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture(scope="module")
def service(lexical_database_path: Path):
    repository = LexicalRepository(lexical_database_path)
    search_service = LexicalSearchService(repository)
    try:
        yield search_service
    finally:
        search_service.close()


@pytest.fixture(scope="module")
def pack_manifest() -> dict:
    return json.loads(PACK_MANIFEST.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pack_payload() -> dict:
    raw = gzip.decompress(PACK_ARTIFACT.read_bytes())
    return json.loads(raw.decode("utf-8"))


def test_lx6_citation_reconciliation_fixes_source_vs_dictionary_counts(
    lexical_database_path: Path, connection: sqlite3.Connection
):
    report = validate_database(lexical_database_path, strict=True)
    assert report["entries"] == 14_197
    assert report["sources"] == 14
    assert report["schema_version"] == 5
    assert report["entries_by_language"] == {
        "aramaic": 653,
        "greek": 5_523,
        "hebrew": 8_021,
    }

    coverage = report["expanded_entry_coverage_by_language"]
    # LX5 reported the Greek expanded-source count (5,598) beside the Greek
    # dictionary count (5,523). The corrected measurement distinguishes the
    # two aggregation levels explicitly.
    assert coverage["greek"]["entries"] == 5_523
    assert coverage["greek"]["entries_with_citation"] == 5_413
    assert coverage["greek"]["expanded_source_entries_with_citation"] == 5_598
    assert coverage["greek"]["entries_with_expanded_data"] == 5_523
    assert coverage["hebrew"]["entries"] == 8_021
    assert coverage["hebrew"]["entries_with_citation"] == 2_532
    assert coverage["hebrew"]["expanded_source_entries_with_citation"] == 2_588
    assert coverage["hebrew"]["entries_with_expanded_data"] == 7_990
    assert coverage["hebrew"]["entries_without_expanded_data"] == 31
    assert coverage["aramaic"]["entries"] == 653
    assert coverage["aramaic"]["entries_with_citation"] == 238
    assert coverage["aramaic"]["expanded_source_entries_with_citation"] == 243
    assert sum(item["entries_with_citation"] for item in coverage.values()) == 8_183
    assert (
        sum(item["expanded_source_entries_with_citation"] for item in coverage.values())
        == 8_429
    )
    assert sum(item["entries_with_expanded_data"] for item in coverage.values()) == 14_166

    depth_counts = report["depth_table_counts"]
    assert depth_counts == {
        "lexical_expanded_entries": 14_947,
        "lexical_senses": 27_170,
        "lexical_sense_citations": 54_442,
        "lexical_semantic_domains": 0,
        "lexical_relations": 23_934,
        "lexical_morphology_explanations": 2_385,
        "lexical_source_decisions": 12,
    }
    assert report["morphology_explanations_by_language"] == {
        "aramaic": 304,
        "greek": 1_464,
        "hebrew": 617,
    }
    assert report["relations_by_type"] == {"related_lemma": 16_312, "root": 7_622}
    assert report["prohibited_sources_imported"] == []
    assert report["permission_restricted_sources_imported"] == []
    assert report["depth_provenance_incomplete"] == 0
    assert report["depth_rows_missing_source_metadata"] == 0
    assert report["depth_senses_missing_definition"] == 0
    assert report["depth_citations_invalid_reference"] == 0
    assert report["depth_orphaned_citations"] == 0
    assert report["depth_relations_missing_target"] == 0
    assert report["depth_morphology_missing_explanation"] == 0

    # The Greek expanded-source count exceeds the dictionary count because
    # TBESG has multiple source entries with the same Strong's number/sense
    # identity; dictionary entries remain 5,523.
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_entries WHERE language = 'greek'"
    ).fetchone()[0] == 5_523
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_senses WHERE language = 'greek'"
    ).fetchone()[0] == 10_252
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_sense_citations WHERE language = 'greek'"
    ).fetchone()[0] == 50_957
    assert connection.execute(
        "SELECT COUNT(DISTINCT strongs_number) FROM lexical_sense_citations "
        "WHERE language = 'greek'"
    ).fetchone()[0] == 5_413
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_sense_citations"
    ).fetchone()[0] == 54_442
    assert connection.execute(
        "SELECT COUNT(DISTINCT book || ' ' || chapter || ':' || verse), "
        "COUNT(DISTINCT book) FROM lexical_sense_citations"
    ).fetchone()[:] == (13_497, 65)
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_entries "
        "WHERE semantic_domain IS NOT NULL AND TRIM(semantic_domain) != ''"
    ).fetchone()[0] == 0

    # Preserve named invariants: homograph separation, source provenance,
    # unresolved-source states, Aramaic classifications, edition-gap handling,
    # translation-independent alignment, and gloss-only fallback states.
    assert report["unresolved_token_strongs"] == 0
    assert report["unresolved_token_lemmas"] == 89
    assert report["mapping_classification_rejected_pairs"] == 90
    assert report["mapping_classification_accepted_pairs"] == 652
    assert report["verse_map_edition_rows"] > 0
    assert report["verse_map_no_equivalent_rows"] > 0
    assert report["coverage_gap_rows"] == 12
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_entries AS e "
        "WHERE e.language = 'hebrew' AND NOT EXISTS ("
        "SELECT 1 FROM lexical_expanded_entries AS x "
        "WHERE x.language = e.language AND x.strongs_number = e.strongs_number)"
    ).fetchone()[0] == 31
    assert connection.execute(
        "SELECT COUNT(*) FROM lexical_entries AS e "
        "WHERE e.language = 'hebrew' AND NOT EXISTS ("
        "SELECT 1 FROM lexical_expanded_entries AS x "
        "WHERE x.language = e.language AND x.strongs_number = e.strongs_number) "
        "AND e.short_definition IS NOT NULL AND TRIM(e.short_definition) != ''"
    ).fetchone()[0] >= 31
    morphology_by_language = report["morphology_by_language"]
    for language in ("greek", "hebrew", "aramaic"):
        value = morphology_by_language[language]
        assert value["morphology_tokens"] > 0
        assert value["morphology_decoded"] == value["morphology_tokens"]
        assert value["morphology_unknown"] == 0
        assert value["morphology_decoded_pct"] == 100.0


def test_lx6_database_manifest_matches_logical_hash(lexical_database_path: Path):
    manifest = json.loads(
        Path("framework/lexical/database/lexicon.manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert compute_logical_hash(lexical_database_path)["logical_sha256"] == EXPECTED_LOGICAL_SHA256
    archive = Path("framework/lexical/database/lexicon.sqlite.gz")
    assert archive.is_file()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == manifest["database"]["archive_sha256"]
    assert manifest["database"]["expanded_bytes"] > 350_000_000
    assert manifest["database"]["archive_bytes"] == archive.stat().st_size
    assert manifest["database"]["expanded_sha256"]


def test_lx6_offline_pack_gzip_header_is_platform_independent():
    payload = b'{"format_version":1,"pack_id":"lexicon"}'
    first = pack_tool.compress_offline_pack(payload)
    second = pack_tool.compress_offline_pack(payload)
    assert first == second
    assert gzip.decompress(first) == payload
    # Fixed 10-byte header: gzip magic, deflate, no flags, mtime 0,
    # maximum-compression XFL, and the fixed OS identifier 0xFF (unknown)
    # instead of a platform-specific Linux (0x03) or macOS (0x13) byte.
    assert first[:10] == b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff"
    assert first[4:8] == b"\x00\x00\x00\x00"
    assert first[9] == 0xFF
    committed = PACK_ARTIFACT.read_bytes()
    assert committed[:10] == first[:10]
    assert committed[9] == 0xFF


def test_lx6_offline_pack_artifact_budget_manifest_and_content(
    pack_manifest, pack_payload, lexical_database_path: Path
):
    raw = PACK_ARTIFACT.read_bytes()
    assert raw[:2] == b"\x1f\x8b"
    assert len(raw) == 8_832_836
    assert len(raw) <= BUDGET_BYTES
    assert pack_manifest["bytes"] == len(raw)
    assert pack_manifest["budget_bytes"] == BUDGET_BYTES
    assert pack_manifest["uncompressed_bytes"] == len(gzip.decompress(raw))
    assert pack_manifest["sha256"] == hashlib.sha256(raw).hexdigest()
    assert pack_manifest["sha256"] == (
        "29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9"
    )
    assert pack_manifest["compression"] == "gzip"
    assert pack_manifest["gzip_mtime"] == 0
    assert raw[4:8] == b"\x00\x00\x00\x00"
    assert pack_manifest["format_version"] == 1
    assert pack_manifest["pack_id"] == "lexicon"
    assert pack_manifest["pack_version"] == EXPECTED_PACK_VERSION
    assert pack_manifest["dataset_schema_version"] == 5
    assert pack_manifest["dataset_logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert pack_manifest["requires_explicit_install"] is True
    assert pack_manifest["auto_download"] is False
    assert pack_manifest["contains_private_text"] is False
    assert pack_manifest["url"] == "/static/data/lexicon/lexicon-pack.json.gz"
    assert pack_manifest["languages"] == ["hebrew", "aramaic", "greek"]
    assert len(pack_manifest["books"]) == 66
    assert pack_manifest["books"][0] == "Genesis"
    assert pack_manifest["books"][-1] == "Revelation"
    assert pack_manifest["limitations"]["offline_scope"]
    assert pack_manifest["limitations"]["privacy"]
    assert "not a complete scholarly library" in pack_manifest["limitations"]["offline_scope"]
    assert "semantic" in pack_manifest["limitations"]["semantic_domains"].lower()

    assert pack_payload["format_version"] == 1
    assert pack_payload["pack_id"] == "lexicon"
    assert pack_payload["pack_version"] == EXPECTED_PACK_VERSION
    assert pack_payload["dataset_logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert pack_payload["dataset_schema_version"] == 5
    assert pack_payload["counts"] == {
        "books": 66,
        "citations": 54_442,
        "entries": 14_197,
        "expanded_entries": 14_947,
        "relations": 23_934,
        "senses": 27_170,
        "sources": 14,
        "tokens": 444_339,
        "verse_map": 31_178,
    }
    assert len(pack_payload["tables"]["entries"]["id"]) == 14_197
    assert len(pack_payload["tables"]["expanded_entries"]["id"]) == 14_947
    assert len(pack_payload["tables"]["senses"]["id"]) == 27_170
    assert len(pack_payload["tables"]["citations"]["sense"]) == 54_442
    assert len(pack_payload["tables"]["relations"]["id"]) == 23_934
    assert len(pack_payload["tables"]["tokens"]["book"]) == 444_339
    assert len(pack_payload["tables"]["verse_map"]["book"]) == 31_178
    assert len(pack_payload["tables"]["morphology_decoded"]) == 4_066
    assert len(pack_payload["tables"]["morphology"]) > 0
    assert len(pack_payload["strings"]) == 398_946
    assert len(pack_payload["sources"]) == 14
    assert len(pack_payload["source_decisions"]) == 12
    assert len(pack_payload["coverage_gaps"]) == 12

    book_index = {name: index for index, name in enumerate(pack_payload["books"])}
    token_books = set(pack_payload["tables"]["tokens"]["book"])
    assert token_books == set(range(len(pack_payload["books"])))
    assert len(token_books) == 66
    assert book_index["Genesis"] == 0 and book_index["Revelation"] == 65
    assert set(pack_payload["tables"]["tokens"]["lang"]) <= {0, 1, 2}
    assert set(pack_payload["tables"]["tokens"]["lang"]) == {0, 1, 2}

    # The compact pack is not a SQLite copy and must not contain private
    # translation text or SQLite headers.
    assert b"SQLite format 3" not in gzip.decompress(raw)
    decoded_text = gzip.decompress(raw).decode("utf-8")
    for sentinel in PRIVATE_SENTINELS:
        assert sentinel not in decoded_text
    assert "translation_text" not in pack_payload
    for key in ("selected_text", "reader_selected_text", "verses", "chapters"):
        assert key not in pack_payload

    # Expanded source depth is present offline, including source attribution.
    assert "Open Scriptures BDB/LexicalIndex" in decoded_text
    assert "Divine Word or Logos" in decoded_text
    assert "Open Scriptures BDB/LexicalIndex" in json.dumps(
        pack_payload["sources"]
    )
    assert "STEPBible TBESG" in json.dumps(pack_payload["sources"])

    # The server-side database is unchanged by offline pack generation.
    assert compute_logical_hash(lexical_database_path)["logical_sha256"] == EXPECTED_LOGICAL_SHA256


def test_lx6_offline_pack_generation_is_deterministic_and_budget_fails_closed(
    tmp_path: Path, pack_manifest
):
    output = tmp_path / "lexicon-pack.json.gz"
    manifest_output = tmp_path / "lexicon-pack.manifest.json"
    manifest = pack_tool.write_offline_pack(
        Path(bundled_lexical_database_path()),
        output,
        manifest_output,
        renderings_path=Path("framework/lexical/database/renderings.json.gz"),
    )
    assert output.read_bytes() == PACK_ARTIFACT.read_bytes()
    assert manifest["sha256"] == pack_manifest["sha256"]
    assert manifest["bytes"] == pack_manifest["bytes"] == 8_832_836
    assert manifest["pack_version"] == pack_manifest["pack_version"]
    assert manifest["counts"] == pack_manifest["counts"]
    # Only the recorded artifact path differs when writing to a temporary path.
    assert manifest["artifact"] == str(output)

    # Budget enforcement is fail-closed; no silent relaxation or truncated pack.
    big_output = tmp_path / "oversize.json.gz"
    big_manifest = tmp_path / "oversize.manifest.json"
    original_build = pack_tool.build_pack_payload
    original_budget = pack_tool.MAX_PACK_GZIP_BYTES
    try:
        pack_tool.build_pack_payload = lambda *args, **kwargs: {
            "format_version": 1,
            "pack_id": "lexicon",
            "pack_version": "test",
            "dataset_logical_sha256": "0" * 64,
            "dataset_schema_version": 5,
            "counts": {"entries": 1, "tokens": 1, "books": 1},
            "books": ["Genesis"],
            "languages": ["hebrew"],
            "limitations": {},
        }
        pack_tool.MAX_PACK_GZIP_BYTES = 1
        with pytest.raises(ValueError, match="budget"):
            pack_tool.write_offline_pack(
                Path(bundled_lexical_database_path()),
                big_output,
                big_manifest,
            )
        assert not big_output.exists()
        assert not big_manifest.exists()
    finally:
        pack_tool.build_pack_payload = original_build
        pack_tool.MAX_PACK_GZIP_BYTES = original_budget


def test_lx6_offline_manifest_exposes_optional_lexicon_pack():
    manifest = offline_module.build_offline_manifest()
    assert "lexicon" in manifest["offline_boundary"]["available"]
    assert "lexiconPack" in manifest["client_stores"]
    packs = {pack["id"]: pack for pack in manifest["packs"]}
    assert list(packs) == ["core", "study", "maps", "sources", "archaeology", "lexicon", "podcast_public"]
    assert packs["core"]["required"] is True
    lexicon = packs["lexicon"]
    assert lexicon["required"] is False
    assert lexicon["strategy"] == "installable_pack"
    assert lexicon["auto_download"] is False
    assert lexicon["requires_explicit_install"] is True
    assert lexicon["size_bytes"] == 8_832_836
    assert lexicon["availability"] == "available"
    assert lexicon["pack_version"] == EXPECTED_PACK_VERSION
    assert lexicon["dataset_logical_sha256"] == EXPECTED_LOGICAL_SHA256
    assert lexicon["format_version"] == 1
    assert lexicon["budget_bytes"] == BUDGET_BYTES
    assert lexicon["url"] == "/static/data/lexicon/lexicon-pack.json.gz"
    assert lexicon["sha256"] == (
        "29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9"
    )
    assert lexicon["counts"]["tokens"] == 444_339
    assert lexicon["counts"]["entries"] == 14_197
    assert "semantic_domains" in lexicon["limitations"]
    assert "ckl_word_studies" in lexicon["limitations"]
    for route in (
        "/api/lexicon/search",
        "/api/lexicon/entry",
        "/api/lexicon/entries/{entry_id}",
        "/api/lexicon/concordance",
        "/api/lexicon/verse-tokens",
        "/api/lexicon/options",
    ):
        assert route in lexicon["routes"]

    pack = offline_module.build_offline_pack("lexicon", study_db_path=Path("unused.sqlite"))
    assert pack["pack_id"] == "lexicon"
    assert pack["size_bytes"] == 8_832_836
    assert pack["auto_download"] is False
    assert pack["requires_explicit_install"] is True
    assert pack["routes"] == lexicon["routes"]


def test_lx6_offline_engine_matches_python_gold_queries(
    service: LexicalSearchService, lexical_database_path: Path
):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the offline engine parity test.")
    script = r"""
const fs = require('fs');
const zlib = require('zlib');
const engineModule = require('./bhf_web/static/lexicon-offline.js');
const payload = JSON.parse(zlib.gunzipSync(fs.readFileSync('bhf_web/static/data/lexicon/lexicon-pack.json.gz')));
const engine = engineModule.createEngine(payload);
const queries = ['G3056', 'H2617', 'חֶסֶד', 'חסד', 'chesed', 'λόγος', 'λόγον', 'H2318'];
const output = {
  searches: {},
  entries: {},
  concordances: {},
  verses: {},
  wordStudies: {},
  options: engine.options(),
};
for (const query of queries) {
  const result = engine.search(query, {language: 'all', page: 1, page_size: 20});
  output.searches[query] = {
    total: result.total,
    matched_on: result.matched_on,
    normalized_strongs: result.normalized_strongs || null,
    strongs: result.results.map((item) => item.strongs_number),
    lemmas: result.results.map((item) => item.lemma),
  };
}
const entryG = engine.entryDetail({language: 'greek', strongs: 'G3056', book: 'John', chapter: 1, verse: 1});
output.entries.G3056 = {
  strongs: entryG.entry.strongs_number,
  lemma: entryG.entry.lemma,
  depth_status: entryG.expanded_depth.status,
  expanded_entries: entryG.expanded_depth.expanded_entries.length,
  first_senses: entryG.expanded_depth.expanded_entries[0].senses.map((s) => ({
    sense_number: s.sense_number,
    definition: s.definition,
    citations: (s.sample_citations || s.citations || []).map((c) => c.reference || c.sample_reference || ""),
  })),
  contextual_status: entryG.expanded_depth.contextual_sense.status,
  contextual_senses: entryG.expanded_depth.contextual_sense.items.map((item) => ({
    sense_number: item.sense_number,
    definition: item.definition,
    source_reference: item.source_reference,
    source: item.source,
  })),
  semantic_domains_status: entryG.expanded_depth.semantic_domains.status,
  ckl_word_studies: entryG.ckl_word_studies,
};
const entryH = engine.entryDetail({language: 'hebrew', strongs: 'H2617'});
output.entries.H2617 = {
  strongs: entryH.entry.strongs_number,
  lemma: entryH.entry.lemma,
  depth_status: entryH.expanded_depth.status,
  expanded_entries: entryH.expanded_depth.expanded_entries.length,
  relations_total: entryH.expanded_depth.relations.total,
  glossary: entryH.entry.short_definition,
};
const concordanceH = engine.concordance({language: 'hebrew', strongs: 'H2617', page: 1, page_size: 25, testament: 'all'});
output.concordances.H2617 = {
  total: concordanceH.total,
  total_pages: concordanceH.total_pages,
  count: concordanceH.occurrences.length,
  first_reference: concordanceH.occurrences[0] && concordanceH.occurrences[0].reference,
};
const concordanceG = engine.concordance({language: 'greek', strongs: 'G3056', page: 1, page_size: 25, testament: 'new'});
output.concordances.G3056 = {
  total: concordanceG.total,
  total_pages: concordanceG.total_pages,
  count: concordanceG.occurrences.length,
  first_reference: concordanceG.occurrences[0] && concordanceG.occurrences[0].reference,
};
for (const [book, chapter, verse] of [
  ['John', 1, 1],
  ['Psalms', 23, 6],
  ['John', 3, 16],
  ['Revelation', 22, 21],
  ['Mark', 9, 44],
]) {
  const tokens = engine.verseTokens(book, chapter, verse);
  output.verses[`${book} ${chapter}:${verse}`] = {
    token_count: tokens.token_count,
    tokens: tokens.tokens.map((token) => ({
      position: token.position,
      strongs_number: token.strongs_number,
      language: token.language,
      surface_form: token.surface_form,
      lemma: token.lemma,
      transliteration: token.transliteration,
      renderings: token.renderings,
      morphology_code: token.morphology_code,
    })),
    versification: {
      status: tokens.versification.status,
      can_align: tokens.versification.can_align,
    },
    alignment_mode: tokens.alignment.mode,
    sources_count: tokens.sources.length,
  };
}
for (const [label, passage] of [
  ['john1_1_word5', {book: 'John', chapter: 1, verse: 1, word_position: 5}],
  ['psalm23_6_word3', {book: 'Psalms', chapter: 23, verse: 6, word_position: 3}],
]) {
  const action = engine.wordStudyAction(passage, '');
  const study = action.metadata.word_study;
  output.wordStudies[label] = {
    action: action.action,
    status: action.status,
    study_status: study.status,
    reference: study.reference,
    language: study.language,
    surface_form: study.surface_form,
    lemma: study.lemma,
    strongs_number: study.strongs_number,
    morphology_code: study.morphology_code,
    contextual_status: study.contextual_sense && study.contextual_sense.status,
    contextual_numbers: ((study.contextual_sense || {}).items || []).map((item) => item.sense_number),
    contextual_definition: ((study.contextual_sense || {}).items || [])[0]?.definition || null,
    depth_status: study.expanded_depth && study.expanded_depth.status,
    lexical_range: study.lexical_range,
  };
}
process.stdout.write(JSON.stringify(output));
"""
    result = subprocess.run(
        [node, "-e", script],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    offline = json.loads(result.stdout)

    expected_searches = {
        "G3056": ("strongs", "G3056", ["G3056"]),
        "H2617": ("strongs", "H2617", ["H2617"]),
        "חֶסֶד": ("lemma", None, None),
        "חסד": ("lemma", None, None),
        "chesed": ("transliteration", None, None),
        "λόγος": ("lemma", None, ["G3056"]),
        "λόγον": ("word_form", None, ["G3056"]),
        "H2318": ("strongs", "H2318", ["H2318"]),
    }
    for query, (matched_on, normalized, strongs) in expected_searches.items():
        online = service.search(query, language="all", page=1, page_size=20)
        offline_result = offline["searches"][query]
        assert offline_result["matched_on"] == matched_on, query
        assert offline_result["normalized_strongs"] == normalized, query
        if strongs is not None:
            assert offline_result["strongs"] == strongs, query
            assert offline_result["strongs"] == [
                item["strongs_number"] for item in online["results"]
            ], query
        assert offline_result["total"] == online["total"], query
        assert offline_result["strongs"] == [
            item["strongs_number"] for item in online["results"]
        ], query
        assert offline_result["lemmas"] == [
            item["lemma"] for item in online["results"]
        ], query
    assert "H2617" in offline["searches"]["חֶסֶד"]["strongs"]
    assert "H2617" in offline["searches"]["חסד"]["strongs"]
    assert "H2617" in offline["searches"]["chesed"]["strongs"]

    online_g = service.entry_detail(
        language="greek", strongs="G3056", book="John", chapter=1, verse=1
    )
    offline_g = offline["entries"]["G3056"]
    assert offline_g["strongs"] == online_g["entry"]["strongs_number"] == "G3056"
    assert offline_g["lemma"] == online_g["entry"]["lemma"] == "λόγος"
    assert offline_g["depth_status"] == online_g["expanded_depth"]["status"] == "expanded"
    online_expanded = online_g["expanded_depth"]["expanded_entries"]
    assert offline_g["expanded_entries"] == len(online_expanded) == 1
    assert offline_g["first_senses"] == [
        {
            "sense_number": sense["sense_number"],
            "definition": sense["definition"],
            "citations": [
                citation.get("reference") or ""
                for citation in (sense.get("sample_citations") or sense.get("citations") or [])
            ],
        }
        for sense in online_expanded[0]["senses"]
    ]
    assert offline_g["contextual_status"] == online_g["expanded_depth"]["contextual_sense"]["status"] == "attested"
    assert offline_g["contextual_senses"] == [
        {
            "sense_number": item["sense_number"],
            "definition": item["definition"],
            "source_reference": item["source_reference"],
            "source": item["source"],
        }
        for item in online_g["expanded_depth"]["contextual_sense"]["items"]
    ]
    assert offline_g["contextual_senses"][0]["sense_number"] == "III"
    assert offline_g["semantic_domains_status"] == "not_available"
    assert offline_g["ckl_word_studies"] == []

    online_h = service.entry_detail(language="hebrew", strongs="H2617")
    offline_h = offline["entries"]["H2617"]
    assert offline_h["strongs"] == online_h["entry"]["strongs_number"] == "H2617"
    assert offline_h["lemma"] == online_h["entry"]["lemma"]
    assert offline_h["depth_status"] == online_h["expanded_depth"]["status"] == "expanded"
    assert offline_h["expanded_entries"] == len(online_h["expanded_depth"]["expanded_entries"])
    assert offline_h["relations_total"] == online_h["expanded_depth"]["relations"]["total"]
    assert offline_h["glossary"] == online_h["entry"]["short_definition"]

    for strongs, language, testament in (
        ("H2617", "hebrew", "all"),
        ("G3056", "greek", "new"),
    ):
        online_concordance = service.concordance(
            language=language, strongs=strongs, page=1, page_size=25, testament=testament
        )
        offline_concordance = offline["concordances"][strongs]
        assert offline_concordance["total"] == online_concordance["total"]
        assert offline_concordance["total_pages"] == online_concordance["total_pages"]
        assert offline_concordance["count"] == len(online_concordance["occurrences"])
        assert offline_concordance["first_reference"] == online_concordance["occurrences"][0]["reference"]

    for book, chapter, verse in (
        ("John", 1, 1),
        ("Psalms", 23, 6),
        ("John", 3, 16),
        ("Revelation", 22, 21),
        ("Mark", 9, 44),
    ):
        online_tokens = service.verse_tokens(book, chapter, verse)
        offline_tokens = offline["verses"][f"{book} {chapter}:{verse}"]
        assert offline_tokens["token_count"] == online_tokens["token_count"]
        assert offline_tokens["versification"] == {
            "status": online_tokens["versification"]["status"],
            "can_align": online_tokens["versification"]["can_align"],
        }
        assert offline_tokens["alignment_mode"] == online_tokens["alignment"]["mode"]
        assert offline_tokens["sources_count"] == len(online_tokens["sources"])
        assert [
            (token["position"], token["strongs_number"], token["language"], token["surface_form"], token["lemma"])
            for token in offline_tokens["tokens"]
        ] == [
            (token["position"], token["strongs_number"], token["language"], token["surface_form"], token["lemma"])
            for token in online_tokens["tokens"]
        ]
        assert [
            token["renderings"] for token in offline_tokens["tokens"]
        ] == [token["renderings"] for token in online_tokens["tokens"]]
        assert [
            token["morphology_code"] for token in offline_tokens["tokens"]
        ] == [token["morphology_code"] for token in online_tokens["tokens"]]
        assert [
            token["transliteration"] for token in offline_tokens["tokens"]
        ] == [token["transliteration"] for token in online_tokens["tokens"]]

    word_study_service = WordStudyService(database_path=str(lexical_database_path))
    for label, passage in (
        ("john1_1_word5", {"book": "John", "chapter": 1, "verse": 1, "word_position": 5}),
        ("psalm23_6_word3", {"book": "Psalms", "chapter": 23, "verse": 6, "word_position": 3}),
    ):
        online_study = dataclasses.asdict(word_study_service.build_word_study(passage))
        offline_study = offline["wordStudies"][label]
        assert offline_study["action"] == "word_study"
        assert offline_study["status"] == "complete"
        assert offline_study["study_status"] == online_study["status"] == "complete"
        for key in ("reference", "language", "surface_form", "lemma", "strongs_number", "morphology_code"):
            assert offline_study[key] == online_study[key], (label, key)
        assert offline_study["contextual_status"] == online_study["contextual_sense"]["status"]
        assert offline_study["contextual_numbers"] == [
            item["sense_number"] for item in online_study["contextual_sense"]["items"]
        ]
        online_items = online_study["contextual_sense"]["items"]
        if online_items:
            assert offline_study["contextual_definition"] == online_items[0]["definition"]
        else:
            assert offline_study["contextual_definition"] is None
        assert offline_study["depth_status"] == online_study["expanded_depth"]["status"]
        assert offline_study["lexical_range"] == online_study["lexical_range"]

    assert offline["options"]["languages"] == [
        {"value": "all", "label": "All languages"},
        {"value": "hebrew", "label": "Hebrew"},
        {"value": "aramaic", "label": "Aramaic"},
        {"value": "greek", "label": "Greek"},
    ]


def test_lx6_offline_pack_is_opt_in_and_service_worker_never_caches_it():
    template = Path("bhf_web/templates/index.html").read_text(encoding="utf-8")
    sw = Path("bhf_web/static/sw.js").read_text(encoding="utf-8")
    manager = Path("bhf_web/static/lexicon-offline-pack.js").read_text(encoding="utf-8")
    http = Path("bhf_web/static/api/http.js").read_text(encoding="utf-8")
    workspace = Path("bhf_web/static/lexicon-workspace.js").read_text(encoding="utf-8")

    assert 'data-lexicon-offline-manager' in template
    assert 'data-lexicon-offline-install' in template
    assert "Download offline lexicon" in template
    assert "data-lexicon-offline-cancel" in template
    assert "data-lexicon-offline-remove" in template
    assert "data-lexicon-offline-progress" in template
    assert "data-lexicon-offline-error" in template
    assert "Removing the offline lexicon deletes only the lexical pack" in template
    assert "lexicon-offline.js" in template
    assert "lexicon-offline-pack.js" in template

    # The pack URL is precached nowhere and the service worker explicitly
    # bypasses it so a stale SW cannot serve an old pack.
    assert "lexicon-pack.json.gz" not in sw
    assert "lexicon-pack.manifest.json" not in sw
    assert 'requestUrl.pathname.startsWith("/static/data/lexicon/")' in sw
    assert 'cache: "no-store"' in sw
    assert "lexicon-offline.js?v=20261227lx6" in sw
    assert "lexicon-offline-pack.js?v=20261227lx6" in sw
    assert 'const CACHE_VERSION = "v90"' in sw
    assert "lexicon-offline-pack.js" in template
    # Script order: offline DB and engine load before the pack manager, and the
    # manager loads before workspace initialization.
    assert template.index("offline/db.js") < template.index("lexicon-offline.js")
    assert template.index("lexicon-offline.js") < template.index("lexicon-offline-pack.js")
    assert template.index("lexicon-offline-pack.js") < template.index("lexicon-workspace.js")

    # No automatic download: the only fetch calls in the manager are the small
    # manifest and the explicitly user-triggered pack URL.
    fetch_calls = re.findall(r"fetch\(", manager)
    assert len(fetch_calls) == 2
    assert "MANIFEST_URL" in manager and "manifest.url" in manager
    assert "navigator.onLine" in manager
    assert "isOnline()" in manager
    assert '"auto_download": false' in PACK_MANIFEST.read_text(encoding="utf-8")

    # Online requests stay online and preserve LX5 scholarly depth; offline
    # requests intercept lexical JSON without network access.
    assert "lexiconOfflineMode" in http
    assert "navigator.onLine === false" in http
    assert "BHFLexiconOfflinePack.handleRequest" in http
    assert "const offlineMode = isOffline();" in workspace
    assert "offlinePack.handleRequest" in workspace

    # Manager privacy: no user data store keys are read or written except the
    # dedicated lexiconPack store and its metadata key. The pack gate only
    # intercepts GET lexical requests and a word_study POST.
    assert 'PACK_STORE = "lexiconPack"' in manager
    assert 'METADATA_KEY = "pack:lexicon"' in manager
    for personal_store in ("translations", "notes", "highlights", "savedStudies"):
        assert f'db.get("{personal_store}"' not in manager
        assert f'db.remove("{personal_store}"' not in manager
    assert "selected_text" not in manager
    assert "translation_text" not in manager
    assert "word_study" in manager
    assert "isLexiconGetPath" in manager


def test_lx6_close_control_is_accessible_and_not_stuck_over_grammar():
    css = Path("bhf_web/static/styles/workspace.css").read_text(encoding="utf-8")
    close_rules = re.findall(r"\.mobile-answer-close\s*\{([^}]*)\}", css)
    assert len(close_rules) >= 2
    for rule in close_rules:
        if "display: none" in rule:
            continue
        assert "width: 44px" in rule
        assert "height: 44px" in rule
        assert "min-width: 44px" in rule
        assert "min-height: 44px" in rule
        assert "position: sticky" not in rule
        assert "position: static" in rule

    htmx = Path("bhf_web/static/htmx-lite.js").read_text(encoding="utf-8")
    assert 'aria-label",\n    "Close answer and return to the reader"' in htmx or (
        'aria-label' in htmx and "Close answer and return to the reader" in htmx
    )
    assert 'data-testid", "mobile-answer-close"' in htmx


def test_lx6_offline_pack_delivery_and_runtime_storage_headroom(pack_manifest: dict):
    database_manifest = json.loads(
        Path("framework/lexical/database/lexicon.manifest.json").read_text(
            encoding="utf-8"
        )
    )
    database = database_manifest["database"]
    expanded_bytes = database["expanded_bytes"]
    archive_bytes = database["archive_bytes"]
    pack_bytes = PACK_ARTIFACT.stat().st_size
    assert archive_bytes == Path(database["archive"]).stat().st_size
    assert pack_bytes == pack_manifest["bytes"]
    assert pack_bytes <= BUDGET_BYTES
    assert expanded_bytes == 381_272_064

    # Vercel runtime `/tmp` must hold the expanded database plus other runtime
    # files. The optional offline lexicon pack is a static client asset and is
    # not extracted or duplicated into `/tmp`; even counting it conservatively
    # against the documented 500 MB budget leaves >100 MB headroom.
    v1_budget = 500_000_000
    assert expanded_bytes + pack_bytes < v1_budget - 100_000_000
    assert archive_bytes + pack_bytes < v1_budget
    vercelignore = Path(".vercelignore").read_text(encoding="utf-8")
    assert "lexicon-pack.json.gz" not in vercelignore
    assert "bhf_web/static/data/lexicon" not in vercelignore
    assert PACK_ARTIFACT.is_file()
    assert PACK_MANIFEST.is_file()

    # Offline pack generation stays a build-time/CLI tool and is not invoked by
    # the runtime service or web routes (no second expanded DB copy at runtime).
    runtime_sources = [
        Path("framework/lexical/service.py"),
        Path("bhf_web/app.py"),
        Path("bhf_web/offline.py"),
        *Path("bhf_web/routes").glob("*.py"),
    ]
    for source_path in runtime_sources:
        source = source_path.read_text(encoding="utf-8")
        assert "tools.build_offline_pack" not in source, source_path
        assert "build_pack_payload" not in source, source_path
        assert "lexicon-pack.json.gz" not in source or source_path == Path(
            "bhf_web/offline.py"
        )
    assert Path("framework/lexical/tools/build_offline_pack.py").is_file()
