import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from bhf_agent.lexicon import LexiconRepository, WordStudyService
from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
)
from framework.lexical import lookup_word
from framework.lexical.repository import LexicalRepository
from framework.lexical.schema import SCHEMA_VERSION, ensure_lexical_schema
import framework.lexical.service as lexical_service
from framework.lexical.service import bundled_lexical_database_path
from framework.lexical.tools.build_lexicon_database import (
    DEFAULT_OUTPUT,
    build_lexicon_database,
)
from framework.lexical.tools.build_word_forms import build_word_forms
from framework.lexical.tools.coverage_report import coverage_report
from framework.lexical.tools.import_greek_strongs import import_greek_strongs
from framework.lexical.tools.import_verse_map import (
    import_verse_map,
    read_kjv_inventory,
    read_verse_map,
)
from framework.lexical.tools.import_verse_tokens import import_verse_tokens
from framework.lexical.provenance import DATASET_LOGICAL_SHA256_KEY, hash_source_paths
from framework.lexical.tools.logical_hash import (
    compute_logical_hash,
    stamp_dataset_identity,
)
from framework.lexical.tools.validate_lexicon import validate_database

ROOT = Path(__file__).resolve().parents[1]
PACKAGED_ARCHIVE = Path(f"{DEFAULT_OUTPUT}.gz")


def _source(name: str) -> dict[str, str]:
    return {
        "name": name,
        "revision": "a" * 40,
        "license": "CC BY 4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "redistribution_status": "CC BY 4.0 attribution required",
        "attribution": "Fixture source attribution.",
        "source_url": "https://example.invalid/source",
    }


def _hebrew_fixture(tmp_path: Path) -> tuple[Path, Path]:
    hebrew = tmp_path / "HebrewStrong.xml"
    hebrew.write_text(
        """<lexicon>
          <entry id="H4428">
            <w xml:lang="heb" xlit="melek" pos="n-m">מֶלֶךְ</w>
            <source>a king</source><usage>king.</usage>
          </entry>
          <entry id="H4430">
            <w xml:lang="arc" xlit="melek" pos="n-m">מֶלֶךְ</w>
            <source>a king (Aramaic)</source><usage>king.</usage>
          </entry>
          <entry id="H2603">
            <w xml:lang="heb" xlit="chanan" pos="v">חָנַן</w>
            <source>to be gracious</source><usage>mercy.</usage>
          </entry>
          <entry id="H2617">
            <w xml:lang="heb" xlit="cheçed" pos="n-m">חֶסֶד</w>
            <source>covenant loyalty</source><usage>mercy.</usage>
          </entry>
          <entry id="H1961">
            <w xml:lang="heb" xlit="hayah" pos="v">הָיָה</w>
            <source>to be, become</source><usage>was.</usage>
          </entry>
        </lexicon>""",
        encoding="utf-8",
    )
    greek = tmp_path / "strongsgreek.xml"
    greek.write_text(
        """<strongsdictionary>
          <entries>
            <entry strongs="01519">
              <strongs>1519</strongs>
              <greek unicode="εἰς" translit="eis" />
              <strongs_def>into, unto</strongs_def>
            </entry>
            <entry strongs="01520">
              <strongs>1520</strongs>
              <greek unicode="εἷς" translit="heis" />
              <strongs_def>one</strongs_def>
            </entry>
            <entry strongs="01492">
              <strongs>1492</strongs>
              <greek unicode="εἴδω" translit="eidō" />
              <strongs_def>to know, perceive</strongs_def>
            </entry>
          </entries>
        </strongsdictionary>""",
        encoding="utf-8",
    )
    return hebrew, greek


def _osk_fixture(tmp_path: Path) -> Path:
    osis = tmp_path / "Dan.xml"
    osis.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
        <osis xmlns="http://www.bibletechnologies.net/2003/OSIS/namespace">
          <osisText>
            <div type="book" osisID="Dan">
              <chapter osisID="Dan.2">
                <verse osisID="Dan.2.4">
                  <w lemma="4430" morph="ANcmsd/Td" id="ar1">מַלְכָּ/א֙</w>
                </verse>
                <verse osisID="Dan.2.9">
                  <w lemma="l" morph="AR/Ncfsc" id="ar2">לִ/י</w>
                </verse>
              </chapter>
              <chapter osisID="Dan.7">
                <verse osisID="Dan.7.1">
                  <w lemma="b/8140" morph="AR/Ncfsc" id="ar3">בִּ/שְׁנַ֣ת</w>
                </verse>
              </chapter>
            </div>
          </osisText>
        </osis>""",
        encoding="utf-8",
    )
    return osis


def test_aramaic_entries_and_oshb_tokens_use_source_language(tmp_path: Path):
    hebrew, greek = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(
        hebrew=hebrew,
        greek=greek,
        output=database,
        hebrew_revision="a" * 40,
        greek_revision="a" * 40,
    )

    aramaic = lookup_word(language="aramaic", strongs="H4430", database_path=database)
    hebrew_entry = lookup_word(language="hebrew", strongs="H4428", database_path=database)
    assert aramaic["lemma"] == "מֶלֶךְ"
    assert hebrew_entry["lemma"] == "מֶלֶךְ"
    assert lookup_word(language="hebrew", strongs="H4430", database_path=database) is None

    import_verse_tokens(
        database,
        source=_source("OSHB fixture"),
        verse_words=[
            {
                "book": "Daniel",
                "chapter": 2,
                "verse": 4,
                "word_position": 5,
                "language": "aramaic",
                "surface_form": "מַלְכָּ/א֙",
                "lemma": "4430",
                "strongs_number": "H4430",
                "morphology_code": "ANcmsd/Td",
            },
            {
                "book": "Daniel",
                "chapter": 2,
                "verse": 9,
                "word_position": 23,
                "language": "aramaic",
                "surface_form": "לִ/י",
                "lemma": "l",
                "morphology_code": "AR/Ncfsc",
            },
        ],
        strict=True,
    )
    connection = sqlite3.connect(database)
    try:
        rows = connection.execute(
            "SELECT language, strongs_number, resolution_status, resolution_reason "
            "FROM verse_words ORDER BY verse"
        ).fetchall()
    finally:
        connection.close()
    assert rows[0] == ("aramaic", "H4430", "resolved", None)
    assert rows[1] == (
        "aramaic",
        None,
        "prefix_or_particle",
        "prefix_token_without_strongs:l",
    )

    service = WordStudyService(database_path=database)
    result = service.build_word_study(
        {
            "book": "Daniel",
            "chapter": 2,
            "start_verse": 4,
            "word_position": 5,
        }
    )
    assert result.status == "complete"
    assert result.language == "aramaic"
    assert result.strongs_number == "H4430"
    assert [entry.strongs_number for entry in result.lexical_entries] == ["H4430"]
    assert result.morphology["part_of_speech"] == "noun"
    assert result.morphology["gender"] == "masculine"
    assert result.morphology["number"] == "singular"
    assert result.morphology["state"] == "determined"


def test_oshb_aramaic_token_language_comes_from_morphology(tmp_path: Path):
    from framework.lexical.tools.import_verse_tokens import read_oshb_osis

    rows = read_oshb_osis(_osk_fixture(tmp_path))
    assert [row["language"] for row in rows] == ["aramaic", "aramaic", "aramaic"]
    assert rows[0]["morphology_code"] == "ANcmsd/Td"
    assert rows[2]["strongs_number"] == "H8140"


def test_exact_lemma_identity_never_merges_distinct_lemmas(tmp_path: Path):
    assert normalize_script_form("εἰς", language="greek") == normalize_script_form(
        "εἷς", language="greek"
    )
    assert normalize_lemma_identity("εἰς", language="greek") != normalize_lemma_identity(
        "εἷς", language="greek"
    )
    assert normalize_lemma_identity("חָנַן", language="hebrew") != normalize_lemma_identity(
        "חֲנַן", language="hebrew"
    )

    hebrew, greek = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(hebrew=hebrew, greek=greek, output=database)
    import_verse_tokens(
        database,
        source=_source("Greek fixture"),
        verse_words=[
            {
                "book": "John",
                "chapter": 1,
                "verse": 1,
                "word_position": 1,
                "language": "greek",
                "surface_form": "εἰς",
                "lemma": "εἰς",
                "strongs_number": "G1519",
            },
            {
                "book": "John",
                "chapter": 1,
                "verse": 3,
                "word_position": 10,
                "language": "greek",
                "surface_form": "ἕν",
                "lemma": "εἷς",
                "strongs_number": "G1520",
                "morphology_code": "A-NSN",
            },
        ],
    )
    repository = LexicalRepository(database)
    try:
        assert [
            entry.strongs_number
            for entry in repository.lookup_by_lemma_exact("greek", "εἰς")
        ] == ["G1519"]
        assert [
            entry.strongs_number
            for entry in repository.lookup_by_lemma_exact("greek", "εἷς")
        ] == ["G1520"]
        assert [
            entry.strongs_number for entry in repository.lookup_by_lemma("greek", "εἰς")
        ] == ["G1519", "G1520"]
    finally:
        repository.close()


def test_word_forms_are_rebuilt_reproducibly_and_searchable(tmp_path: Path):
    hebrew, _ = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(hebrew=hebrew, output=database)
    import_verse_tokens(
        database,
        source=_source("Hebrew fixture"),
        verse_words=[
            {
                "book": "Psalms",
                "chapter": 23,
                "verse": 6,
                "word_position": 3,
                "language": "hebrew",
                "surface_form": "וָ/חֶסֶד",
                "lemma": "חֶסֶד",
                "strongs_number": "H2617",
                "morphology_code": "HC/Ncmsa",
            },
            {
                "book": "Psalms",
                "chapter": 23,
                "verse": 6,
                "word_position": 4,
                "language": "hebrew",
                "surface_form": "וָ/חֶסֶד",
                "lemma": "חֶסֶד",
                "strongs_number": "H2617",
                "morphology_code": "HC/Ncmsa",
            },
        ],
    )
    first = build_word_forms(database)
    second = build_word_forms(database)
    assert first == second
    assert first["word_forms"] == 1
    assert first["hebrew"] == 1

    repository = LexicalRepository(database)
    try:
        forms = repository.lookup_word_form("hebrew", "וָ/חֶסֶד")
        assert len(forms) == 1
        assert forms[0].strongs_number == "H2617"
        assert forms[0].resolution_status == "resolved"
    finally:
        repository.close()
    entry = lookup_word(language="hebrew", transliteration="hesed", database_path=database)
    assert entry["strongs_number"] == "H2617"


def test_macula_greek_strongs_mapping_and_compound_source_gap(tmp_path: Path):
    _, greek = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(greek=greek, output=database)
    import_verse_tokens(
        database,
        source=_source("MorphGNT fixture"),
        verse_words=[
            {
                "book": "Matthew",
                "chapter": 6,
                "verse": 8,
                "word_position": 5,
                "language": "greek",
                "surface_form": "οἶδεν",
                "lemma": "οἶδα",
                "morphology_code": "V-3XAI-S--",
            },
            {
                "book": "John",
                "chapter": 1,
                "verse": 3,
                "word_position": 10,
                "language": "greek",
                "surface_form": "ἕν",
                "lemma": "εἷς",
                "morphology_code": "A-NSN",
            },
            {
                "book": "Acts",
                "chapter": 1,
                "verse": 1,
                "word_position": 1,
                "language": "greek",
                "surface_form": "συνεῖδον",
                "lemma": "σύνοιδα",
                "morphology_code": "V-2AAI-3P",
            },
        ],
    )
    macula = tmp_path / "macula"
    macula.mkdir()
    (macula / "40-matthew.xml").write_text(
        """<book lang="el" id="MAT"><sentence><p>
          <w ref="MAT 6:8!5" strong="1492">οἶδεν</w>
        </p></sentence></book>""",
        encoding="utf-8",
    )
    (macula / "04-john.xml").write_text(
        """<book lang="el" id="JHN"><sentence><p>
          <w ref="JHN 1:3!10" strong="1520">ἕν</w>
        </p></sentence></book>""",
        encoding="utf-8",
    )
    (macula / "05-acts.xml").write_text(
        """<book lang="el" id="ACT"><sentence><p>
          <w ref="ACT 1:1!1" strong="4862+1492">συνεῖδον</w>
        </p></sentence></book>""",
        encoding="utf-8",
    )
    report = import_greek_strongs(
        database, macula_dir=macula, revision="b" * 40
    )
    assert report["updated_tokens"] == 3
    assert report["resolved"] == 2
    assert report["compound_form"] == 1

    connection = sqlite3.connect(database)
    try:
        rows = connection.execute(
            "SELECT strongs_number, resolution_status, resolution_reason, strongs_source "
            "FROM verse_words ORDER BY book, verse"
        ).fetchall()
    finally:
        connection.close()
    assert rows[0] == (
        None,
        "source_gap",
        "compound_form:4862+1492",
        None,
    )

    service = WordStudyService(database_path=database)
    result = service.build_word_study(
        {
            "book": "Matthew",
            "chapter": 6,
            "start_verse": 8,
            "word_position": 5,
        }
    )
    assert result.status == "complete"
    assert result.strongs_number == "G1492"
    assert result.morphology["part_of_speech"] == "verb"
    assert result.morphology["tense"] == "perfect"
    assert result.morphology["voice"] == "active"
    john = service.build_word_study(
        {
            "book": "John",
            "chapter": 1,
            "start_verse": 3,
            "word_position": 10,
        }
    )
    assert john.strongs_number == "G1520"
    assert [entry.strongs_number for entry in john.lexical_entries] == ["G1520"]


def test_verse_map_resolves_english_references_and_marks_superscription(tmp_path: Path):
    hebrew, _ = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(hebrew=hebrew, output=database)
    import_verse_tokens(
        database,
        source=_source("OSHB fixture"),
        verse_words=[
            {
                "book": "Psalms",
                "chapter": 51,
                "verse": 1,
                "word_position": 1,
                "language": "hebrew",
                "surface_form": "לַ/מְנַצֵּחַ",
                "lemma": "l/5329",
                "strongs_number": "H5329",
            },
            {
                "book": "Psalms",
                "chapter": 51,
                "verse": 3,
                "word_position": 1,
                "language": "hebrew",
                "surface_form": "חָנֵּנִי",
                "lemma": "חָנַן",
                "strongs_number": "H2603",
                "morphology_code": "HVqv2ms/Sp1cs",
            },
            {
                "book": "Joel",
                "chapter": 3,
                "verse": 1,
                "word_position": 1,
                "language": "hebrew",
                "surface_form": "וְ/הָיָה",
                "lemma": "c/1961",
                "strongs_number": "H1961",
            },
        ],
    )
    verse_map = tmp_path / "VerseMap.xml"
    verse_map.write_text(
        """<verseMap xmlns="http://www.APTBibleTools.com/namespace">
          <book osisID="Ps">
            <verse wlc="Ps.51.2" kjv="Ps.51.1" type="full"/>
            <verse wlc="Ps.51.3" kjv="Ps.51.1" type="full"/>
          </book>
          <book osisID="Joel">
            <verse wlc="Joel.3.1" kjv="Joel.2.28" type="full"/>
          </book>
        </verseMap>""",
        encoding="utf-8",
    )
    rows = read_verse_map(verse_map)
    assert len(rows) == 3
    inventory = tmp_path / "kjv_inventory.json"
    import json

    inventory.write_text(
        json.dumps(
            {
                "books": [
                    {
                        "name": "Psalms",
                        "chapters": [
                            {
                                "chapter": 51,
                                "verses": [
                                    {"verse": 1},
                                    {"verse": 2},
                                    {"verse": 3},
                                ],
                            }
                        ],
                    },
                    {
                        "name": "Joel",
                        "chapters": [
                            {"chapter": 2, "verses": [{"verse": 28}]},
                            {"chapter": 3, "verses": [{"verse": 1}]},
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    assert ("Psalms", 51, 1) in read_kjv_inventory(inventory)
    result = import_verse_map(
        database,
        verse_map_path=verse_map,
        kjv_inventory_path=inventory,
        revision="c" * 40,
    )
    assert result["verified_verse_map"] == 3
    assert result["derived_identity"] == 0
    assert result["explicit_ambiguous"] == 0
    assert result["explicit_no_equivalent"] == 3
    assert result["token_only"] == 1
    assert result["verse_map"] == 7

    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    try:
        verified = connection.execute(
            "SELECT token_chapter, token_verse, relationship, mapping_origin "
            "FROM verse_map WHERE book = 'Psalms' AND english_chapter = 51 "
            "AND english_verse = 1 ORDER BY token_verse"
        ).fetchall()
        assert [(row["token_chapter"], row["token_verse"]) for row in verified] == [
            (51, 2),
            (51, 3),
        ]
        assert {row["relationship"] for row in verified} == {"merged"}
        assert {row["mapping_origin"] for row in verified} == {"verified_map"}
        same_reference_gap = connection.execute(
            "SELECT relationship, mapping_origin, reason, token_chapter, token_verse "
            "FROM verse_map "
            "WHERE book = 'Psalms' AND english_chapter = 51 AND english_verse = 3"
        ).fetchall()
        assert len(same_reference_gap) == 1
        assert same_reference_gap[0]["relationship"] == "no_equivalent"
        assert same_reference_gap[0]["mapping_origin"] == "explicit_no_equivalent"
        assert same_reference_gap[0]["reason"] == (
            "edition_gap:source_token_at_reference_maps_to_other_english_verse"
        )
        assert (same_reference_gap[0]["token_chapter"], same_reference_gap[0]["token_verse"]) == (51, 3)
        no_equivalent = connection.execute(
            "SELECT relationship, mapping_type, token_chapter, token_verse FROM verse_map "
            "WHERE book = 'Psalms' AND english_chapter = 51 AND english_verse = 2"
        ).fetchall()
        assert len(no_equivalent) == 1
        assert no_equivalent[0]["relationship"] == "no_equivalent"
        assert no_equivalent[0]["mapping_type"] == "none"
        token_only = connection.execute(
            "SELECT token_chapter, token_verse, english_chapter FROM verse_map "
            "WHERE book = 'Psalms' AND relationship = 'token_only'"
        ).fetchall()
        assert [(row[0], row[1], row[2]) for row in token_only] == [(51, 1, 0)]
    finally:
        connection.close()

    service = WordStudyService(database_path=database)
    psalm = service.build_word_study(
        {
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 1,
            "word_position": 1,
        }
    )
    assert psalm.status == "ambiguous"
    assert len(psalm.ambiguities) == 1
    assert psalm.ambiguities[0].strongs_number == "H2603"
    assert "merged versification mapping" in (psalm.message or "")

    psalm_direct_mapping = service.build_word_study(
        {
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 3,
            "word_position": 1,
        }
    )
    assert psalm_direct_mapping.status == "unavailable"
    assert "no-equivalent" in (psalm_direct_mapping.message or "")

    psalm_no_equivalent = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 2}
    )
    assert psalm_no_equivalent.status == "unavailable"
    assert "no-equivalent" in (psalm_no_equivalent.message or "")

    joel = service.build_word_study(
        {"book": "Joel", "chapter": 2, "start_verse": 28, "word_position": 1}
    )
    assert joel.status == "complete"
    assert joel.strongs_number == "H1961"
    assert joel.reference == "Joel 2:28"


def test_coverage_validator_rejects_incomplete_provenance_and_emits_language_report(
    tmp_path: Path,
):
    hebrew, greek = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(
        hebrew=hebrew,
        greek=greek,
        output=database,
        hebrew_revision="a" * 40,
        greek_revision="a" * 40,
    )
    report = validate_database(database, strict=True)
    assert report["source_provenance_complete"] is True
    assert report["resolution_status_counts"] == {}
    coverage = coverage_report(database)
    assert coverage["entries_by_language"] == {
        "aramaic": 1,
        "greek": 3,
        "hebrew": 4,
    }
    assert coverage["word_forms"]["by_language"] == {
        "hebrew": 0,
        "aramaic": 0,
        "greek": 0,
    }
    assert coverage["tokens"]["total"] == 0

    connection = sqlite3.connect(database)
    try:
        connection.execute(
            "UPDATE lexical_sources SET content_hash = '' WHERE source = ?",
            ("Open Scriptures Hebrew Lexicon",),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ValueError, match="incomplete source provenance"):
        validate_database(database, strict=True)


@pytest.fixture(scope="module")
def packaged_database(tmp_path_factory):
    if not PACKAGED_ARCHIVE.is_file():
        pytest.skip("packaged lexicon.sqlite.gz is not present")
    directory = tmp_path_factory.mktemp("packaged-lexicon")
    database = directory / "lexicon.sqlite"
    with gzip.open(PACKAGED_ARCHIVE, "rb") as source, database.open("wb") as destination:
        shutil.copyfileobj(source, destination)
    return database


def test_packaged_corpus_counts_coverage_and_provenance(packaged_database: Path):
    report = validate_database(packaged_database, strict=True)
    assert report["entries"] == 14_197
    assert report["entries_by_language"] == {
        "aramaic": 653,
        "greek": 5_523,
        "hebrew": 8_021,
    }
    assert report["schema_version"] == SCHEMA_VERSION
    assert report["verse_words"] == 444_339
    assert report["word_forms"] == 136_361
    assert report["unresolved_token_strongs"] == 0
    assert report["unresolved_token_lemmas"] == 89
    assert report["unresolved_lemma_only_tokens"] == 89
    assert report["unresolved_lemma_only_by_table"]["verse_words"] == 89
    assert report["unresolved_lemma_only_by_table"]["word_forms"] == 81
    assert report["tokens_missing_resolution_status"] == 0
    assert report["tokens_invalid_language"] == 0
    assert report["sources_non_pinned_revision"] == 0
    assert report["source_provenance_complete"] is True
    assert report["source_lemma_missing_tokens"] == 0
    assert report["source_lemma_missing_word_form"] == 0
    assert report["greek_lemma_overwritten_tokens"] == 0
    assert report["greek_lemma_overwritten_word_form"] == 0
    assert report["resolved_tokens_missing_dictionary_lemma"] == 0
    assert report["resolved_tokens_missing_compatibility"] == 0
    assert report["resolved_tokens_incompatible"] == 0
    assert report["rejected_mapping_tokens"] == 109
    assert report["rejected_mapping_tokens_with_lexical_identity"] == 0
    assert report["resolution_status_counts"] == {
        "prefix_or_particle": 6_629,
        "resolved": 573_853,
        "source_gap": 218,
    }
    assert report["verse_map_rows"] == 31_178
    assert report["verse_map_by_origin"] == {
        "derived_identity": 29_088,
        "edition_versification": 7,
        "explicit_ambiguous": 4,
        "explicit_no_equivalent": 31,
        "token_only": 70,
        "verified_map": 1_978,
    }
    assert report["verse_map_partial_rows"] == 17
    assert report["verse_map_full_rows_with_partial_segments"] == 0
    assert report["verse_map_multi_row_full_groups"] == 0
    assert report["verse_map_derived_identity_mismatch"] == 0
    assert report["verse_map_no_equivalent_with_tokens"] == 0
    assert report["coverage_gap_rows"] == 12
    assert report["coverage_gap_verses"] == 12
    assert report["coverage_gap_tokens"] == 187
    assert report["mapping_classification_rejected_pairs"] == 90
    assert report["mapping_classification_rejected_tokens"] == 109
    metadata = report["lexical_metadata"]
    assert metadata["dataset_license"] == "CC BY-SA 4.0"
    assert metadata["dataset_license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"
    assert "Open Scriptures Hebrew Bible" in metadata["dataset_attribution"]
    assert "MorphGNT" in metadata["dataset_attribution"]
    assert "MACULA" in metadata["dataset_attribution"]
    assert "Changes:" in metadata["dataset_changes"]

    coverage = report["token_coverage_by_language"]
    assert coverage["hebrew"]["tokens"] == 301_837
    assert coverage["hebrew"]["resolved"] == 295_957
    assert coverage["hebrew"]["prefix_or_particle"] == 5_880
    assert coverage["aramaic"]["tokens"] == 4_948
    assert coverage["aramaic"]["resolved"] == 4_851
    assert coverage["aramaic"]["prefix_or_particle"] == 97
    assert coverage["greek"]["tokens"] == 137_554
    assert coverage["greek"]["stored_strongs"] == 137_438
    assert coverage["greek"]["stored_strongs_pct"] == 99.9157
    assert coverage["greek"]["resolved"] == 137_438
    assert coverage["greek"]["source_gap"] == 116
    for stats in coverage.values():
        assert stats["morphology_decoded_pct"] == 100.0
    assert report["morphology_by_language"]["aramaic"]["morphology_unknown"] == 0


def test_packaged_corpus_aramaic_gold_fixtures(packaged_database: Path):
    repository = LexicalRepository(packaged_database)
    try:
        assert [
            entry.language
            for entry in repository.lookup_by_strongs("aramaic", "H4430")
        ] == ["aramaic"]
        assert repository.lookup_by_strongs("hebrew", "H4430") == []
        assert repository.lookup_by_strongs_any_language("H426")[0].language == "hebrew"
        assert repository.lookup_word_form("hebrew", "חֶסֶד")[0].strongs_number == "H2617"
    finally:
        repository.close()

    service = WordStudyService(repository=LexiconRepository(packaged_database))
    daniel = service.build_word_study(
        {
            "book": "Daniel",
            "chapter": 2,
            "start_verse": 4,
            "word_position": 5,
        }
    )
    assert daniel.status == "complete"
    assert daniel.language == "aramaic"
    assert daniel.strongs_number == "H4430"
    assert [entry.strongs_number for entry in daniel.lexical_entries] == ["H4430"]
    assert [entry.strongs_number for entry in daniel.homograph_entries] == ["H4431"]
    assert daniel.morphology["language_marker"] == "aramaic"
    assert daniel.morphology["part_of_speech"] == "noun"
    assert daniel.morphology["gender"] == "masculine"
    assert daniel.morphology["number"] == "singular"
    assert daniel.morphology["state"] == "determined"

    daniel_seven = service.build_word_study(
        {"book": "Daniel", "chapter": 7, "start_verse": 1, "word_position": 1}
    )
    assert daniel_seven.language == "aramaic"
    assert daniel_seven.strongs_number == "H8140"
    assert daniel_seven.morphology["part_of_speech"] == "noun"
    assert daniel_seven.morphology["gender"] == "feminine"
    assert daniel_seven.morphology["number"] == "singular"
    assert daniel_seven.morphology["state"] == "construct"

    ezra = service.build_word_study(
        {"book": "Ezra", "chapter": 4, "start_verse": 8, "word_position": 2}
    )
    assert ezra.status == "complete"
    assert ezra.language == "aramaic"
    assert ezra.strongs_number == "H1169"


def test_packaged_corpus_hebrew_and_greek_gold_fixtures(packaged_database: Path):
    service = WordStudyService(repository=LexiconRepository(packaged_database))

    genesis = service.build_word_study(
        {"book": "Genesis", "chapter": 1, "start_verse": 1, "word_position": 2}
    )
    assert genesis.status == "complete"
    assert genesis.strongs_number == "H1254"
    assert genesis.morphology["part_of_speech"] == "verb"
    assert genesis.morphology["stem"] == "qal"
    assert genesis.morphology["conjugation"] == "perfect"
    assert (genesis.morphology["person"], genesis.morphology["gender"], genesis.morphology["number"]) == (
        "third",
        "masculine",
        "singular",
    )

    psalm23 = service.build_word_study(
        {"book": "Psalms", "chapter": 23, "start_verse": 6, "word_position": 3}
    )
    assert psalm23.status == "complete"
    assert psalm23.strongs_number == "H2617"
    assert [entry.strongs_number for entry in psalm23.lexical_entries] == ["H2617"]
    assert psalm23.morphology["part_of_speech"] == "noun"
    assert psalm23.morphology["state"] == "absolute"

    psalm51 = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 3, "word_position": 1}
    )
    assert psalm51.status == "complete"
    assert psalm51.strongs_number == "H3588"
    assert psalm51.surface_form == "כִּֽי"

    psalm51_hebrew_content = service.build_word_study(
        {
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 1,
            "strongs_number": "H2603",
        }
    )
    assert psalm51_hebrew_content.status == "complete"
    assert psalm51_hebrew_content.strongs_number == "H2603"
    assert [
        entry.strongs_number for entry in psalm51_hebrew_content.lexical_entries
    ] == ["H2603"]
    assert "H2603" not in [
        entry.strongs_number
        for entry in psalm51_hebrew_content.homograph_entries
    ]
    assert psalm51_hebrew_content.morphology["part_of_speech"] == "verb"
    assert psalm51_hebrew_content.morphology["conjugation"] == "imperative"
    assert psalm51_hebrew_content.morphology["person"] == "second"
    assert psalm51_hebrew_content.morphology["gender"] == "masculine"
    assert psalm51_hebrew_content.morphology["number"] == "singular"
    assert psalm51_hebrew_content.morphology["suffixes"][0]["person"] == "first"
    assert psalm51_hebrew_content.morphology["suffixes"][0]["number"] == "singular"

    english_psalm51 = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 1, "word_position": 1}
    )
    assert english_psalm51.status == "ambiguous"
    assert len(english_psalm51.ambiguities) == 16
    assert "merged versification mapping" in (english_psalm51.message or "")
    assert "H2603" in {
        word.strongs_number for word in english_psalm51.ambiguities
    }

    prefix = service.build_word_study(
        {"book": "1 Chronicles", "chapter": 2, "start_verse": 3, "word_position": 8}
    )
    assert prefix.status == "unavailable"
    assert "prefix_or_particle" in prefix.message
    assert "prefix_token_without_strongs:l" in prefix.message

    aramaic_prefix = service.build_word_study(
        {"book": "Daniel", "chapter": 2, "start_verse": 9, "word_position": 23}
    )
    assert aramaic_prefix.status == "unavailable"
    assert "prefix_or_particle" in aramaic_prefix.message
    assert "prefix_token_without_strongs:l" in aramaic_prefix.message

    john1 = service.build_word_study(
        {"book": "John", "chapter": 1, "start_verse": 1, "word_position": 5}
    )
    assert john1.status == "complete"
    assert john1.strongs_number == "G3056"
    assert john1.morphology["part_of_speech"] == "noun"
    assert john1.morphology["case"] == "nominative"

    john3 = service.build_word_study(
        {"book": "John", "chapter": 1, "start_verse": 3, "word_position": 10}
    )
    assert john3.status == "complete"
    assert john3.strongs_number == "G1520"
    assert [entry.strongs_number for entry in john3.lexical_entries] == ["G1520"]
    assert "G1519" not in [entry.strongs_number for entry in john3.lexical_entries]
    assert [entry.strongs_number for entry in john3.homograph_entries] == ["G1519"]
    assert john3.morphology["part_of_speech"] == "adjective"
    assert john3.morphology["case"] == "nominative"

    john316 = service.build_word_study(
        {"book": "John", "chapter": 3, "start_verse": 16, "word_position": 5}
    )
    assert john316.status == "complete"
    assert john316.strongs_number == "G2316"

    matthew = service.build_word_study(
        {"book": "Matthew", "chapter": 6, "start_verse": 8, "word_position": 5}
    )
    assert matthew.status == "complete"
    assert matthew.strongs_number == "G1492"
    assert matthew.morphology["part_of_speech"] == "verb"
    assert matthew.morphology["tense"] == "perfect"
    assert matthew.morphology["voice"] == "active"
    assert matthew.morphology["mood"] == "indicative"

    revelation = service.build_word_study(
        {"book": "Revelation", "chapter": 22, "start_verse": 21, "word_position": 2}
    )
    assert revelation.status == "complete"
    assert revelation.strongs_number == "G5485"

    connection = sqlite3.connect(packaged_database)
    try:
        provenance = connection.execute(
            "SELECT strongs_source, resolution_status FROM verse_words "
            "WHERE book = 'Matthew' AND chapter = 6 AND verse = 8 AND word_position = 5 "
            "AND language = 'greek'"
        ).fetchone()
        mapped = connection.execute(
            "SELECT token_chapter, token_verse FROM verse_map "
            "WHERE book = 'Joel' AND english_chapter = 2 AND english_verse = 28"
        ).fetchall()
        malachi = connection.execute(
            "SELECT token_chapter, token_verse FROM verse_map "
            "WHERE book = 'Malachi' AND english_chapter = 4 AND english_verse = 1"
        ).fetchall()
        psalm = connection.execute(
            "SELECT token_chapter, token_verse FROM verse_map "
            "WHERE book = 'Psalms' AND english_chapter = 51 AND english_verse = 1 "
            "ORDER BY token_verse"
        ).fetchall()
    finally:
        connection.close()
    assert provenance == ("MACULA Greek SBLGNT Strongs Mapping", "resolved")
    assert mapped == [(3, 1)]
    assert malachi == [(3, 19)]
    assert psalm == [(51, 2), (51, 3)]

    joel = service.build_word_study(
        {"book": "Joel", "chapter": 2, "start_verse": 28}
    )
    assert joel.status == "ambiguous"
    assert len(joel.ambiguities) == 18
    malachi_result = service.build_word_study(
        {"book": "Malachi", "chapter": 4, "start_verse": 1}
    )
    assert malachi_result.status == "ambiguous"
    assert len(malachi_result.ambiguities) == 26


def test_packaged_corpus_mapping_and_identity_integrity(packaged_database: Path):
    import json

    report = validate_database(packaged_database, strict=True)
    assert report["verse_map_rows"] == 31_178
    assert report["verse_map_by_origin"] == {
        "derived_identity": 29_088,
        "edition_versification": 7,
        "explicit_ambiguous": 4,
        "explicit_no_equivalent": 31,
        "token_only": 70,
        "verified_map": 1_978,
    }
    assert report["verse_map_partial_rows"] == 17
    assert report["verse_map_full_rows_with_partial_segments"] == 0
    assert report["verse_map_multi_row_full_groups"] == 0
    assert report["verse_map_derived_identity_mismatch"] == 0
    assert report["verse_map_no_equivalent_with_tokens"] == 0
    assert report["coverage_gap_rows"] == 12
    assert report["coverage_gap_verses"] == 12
    assert report["coverage_gap_tokens"] == 187
    assert report["mapping_classification_rejected_pairs"] == 90
    assert report["mapping_classification_rejected_tokens"] == 109

    connection = sqlite3.connect(packaged_database)
    connection.row_factory = sqlite3.Row
    try:
        inventory = read_kjv_inventory(ROOT / "bhf_agent" / "data" / "kjv_bible.json")
        mapped_english = {
            (row["book"], row["english_chapter"], row["english_verse"])
            for row in connection.execute(
                "SELECT DISTINCT book, english_chapter, english_verse FROM verse_map"
            ).fetchall()
        }
        assert inventory <= mapped_english
        token_rows = {
            (row["book"], row["chapter"], row["verse"])
            for row in connection.execute(
                "SELECT DISTINCT book, chapter, verse FROM verse_words"
            ).fetchall()
        }
        unmapped_tokens = connection.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT DISTINCT book, chapter, verse FROM verse_words
            ) AS token
            WHERE NOT EXISTS (
                SELECT 1 FROM verse_map AS mapping
                WHERE mapping.book = token.book
                  AND mapping.token_chapter = token.chapter
                  AND mapping.token_verse = token.verse
            )
            """
        ).fetchone()[0]
        assert unmapped_tokens == 0
        mapped_tokens = {
            (row["book"], row["token_chapter"], row["token_verse"])
            for row in connection.execute(
                "SELECT book, token_chapter, token_verse FROM verse_map "
                "WHERE relationship NOT IN ('no_equivalent', 'token_only')"
            ).fetchall()
        }
        assert token_rows - mapped_tokens == {
            (row["book"], row["token_chapter"], row["token_verse"])
            for row in connection.execute(
                "SELECT book, token_chapter, token_verse FROM verse_map "
                "WHERE relationship = 'token_only'"
            ).fetchall()
        }
        partial_rows = connection.execute(
            "SELECT token_part, english_part, relationship FROM verse_map "
            "WHERE book = 'Psalms' AND token_chapter = 13 AND token_verse = 6 "
            "AND source = 'OSHB VerseMap' ORDER BY token_part"
        ).fetchall()
        assert [(row["token_part"], row["english_part"], row["relationship"]) for row in partial_rows] == [
            ("a", "", "split"),
            ("b", "", "split"),
        ]
        merged_rows = connection.execute(
            "SELECT token_verse, relationship FROM verse_map "
            "WHERE book = 'Psalms' AND english_chapter = 51 AND english_verse = 1 "
            "AND source = 'OSHB VerseMap' ORDER BY token_verse"
        ).fetchall()
        assert [(row[0], row[1]) for row in merged_rows] == [(2, "merged"), (3, "merged")]
        assert connection.execute(
            "SELECT COUNT(*) FROM verse_words WHERE book = 'John' AND language = 'greek' "
            "AND ((chapter = 7 AND verse = 53) OR (chapter = 8 AND verse BETWEEN 1 AND 11))"
        ).fetchone()[0] == 0
        rejected = connection.execute(
            "SELECT strongs_number, lexicon_entry_id, dictionary_lemma, "
            "lemma_compatibility, resolution_status, resolution_reason "
            "FROM verse_words WHERE book = 'Luke' AND chapter = 23 AND verse = 42 "
            "AND word_position = 8 AND language = 'greek'"
        ).fetchone()
        assert rejected["strongs_number"] is None
        assert rejected["lexicon_entry_id"] is None
        assert rejected["dictionary_lemma"] is None
        assert rejected["lemma_compatibility"].startswith("rejected:")
        assert rejected["resolution_status"] == "source_gap"
        assert "incompatible_strongs_mapping:G1519" in rejected["resolution_reason"]
        autos = connection.execute(
            "SELECT source_lemma, lemma, dictionary_lemma, strongs_number, "
            "lemma_compatibility, resolution_status "
            "FROM verse_words WHERE book = 'Matthew' AND chapter = 1 AND verse = 18 "
            "AND word_position = 19 AND language = 'greek'"
        ).fetchone()
        assert tuple(autos) == (
            "αὐτός",
            "αὐτός",
            "αὑτοῦ",
            "G848",
            "cross_source_reflexive_autos",
            "resolved",
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM verse_words WHERE language = 'greek' "
            "AND TRIM(COALESCE(source_lemma, '')) <> '' AND source_lemma <> lemma"
        ).fetchone()[0] == 0
        categories = {
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT classification FROM lexical_mapping_classifications"
            ).fetchall()
        }
        assert {
            "pronoun_paradigm",
            "inflection_paradigm",
            "dictionary_headword_variant",
            "cross_source_reflexive_autos",
            "incompatible_lexical_assignment",
            "unclassified_lemma_mismatch",
        } <= categories
    finally:
        connection.close()

    service = WordStudyService(repository=LexiconRepository(packaged_database))
    psalm_51_1 = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 1}
    )
    assert psalm_51_1.status == "ambiguous"
    assert len(psalm_51_1.ambiguities) == 16
    assert "merged versification mapping" in (psalm_51_1.message or "")
    psalm_51_3 = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 3, "word_position": 1}
    )
    assert psalm_51_3.status == "complete"
    assert psalm_51_3.strongs_number == "H3588"
    psalm_13_5 = service.build_word_study(
        {"book": "Psalms", "chapter": 13, "start_verse": 5}
    )
    assert psalm_13_5.status == "ambiguous"
    assert "split versification mapping" in (psalm_13_5.message or "")
    psalm_3_1 = service.build_word_study(
        {"book": "Psalms", "chapter": 3, "start_verse": 1, "word_position": 1}
    )
    assert psalm_3_1.status == "complete"
    assert psalm_3_1.strongs_number == "H3068"

    joel = service.build_word_study(
        {"book": "Joel", "chapter": 2, "start_verse": 28, "word_position": 1}
    )
    assert joel.status == "complete"
    assert joel.strongs_number == "H1961"

    malachi = service.build_word_study(
        {"book": "Malachi", "chapter": 4, "start_verse": 1, "word_position": 1}
    )
    assert malachi.status == "complete"
    assert malachi.strongs_number == "H3588"

    revelation_grace = service.build_word_study(
        {"book": "Revelation", "chapter": 22, "start_verse": 21, "word_position": 2}
    )
    assert revelation_grace.status == "complete"
    assert revelation_grace.strongs_number == "G5485"
    revelation_13_1 = service.build_word_study(
        {"book": "Revelation", "chapter": 13, "start_verse": 1}
    )
    assert revelation_13_1.status == "ambiguous"
    assert "merged versification mapping" in (revelation_13_1.message or "")
    assert {
        (word.chapter, word.verse) for word in revelation_13_1.ambiguities
    } == {(12, 18), (13, 1)}
    revelation_12_18 = service.build_word_study(
        {"book": "Revelation", "chapter": 12, "start_verse": 18}
    )
    assert revelation_12_18.status == "unavailable"
    assert "No verified English-to-token versification mapping" in (
        revelation_12_18.message or ""
    )

    corinthians_split = service.build_word_study(
        {"book": "2 Corinthians", "chapter": 13, "start_verse": 12}
    )
    assert corinthians_split.status == "ambiguous"
    assert "split versification mapping" in (corinthians_split.message or "")
    acts_split = service.build_word_study(
        {"book": "Acts", "chapter": 19, "start_verse": 41}
    )
    assert acts_split.status == "ambiguous"
    assert "split versification mapping" in (acts_split.message or "")
    kings_ambiguous = service.build_word_study(
        {"book": "1 Kings", "chapter": 20, "start_verse": 3}
    )
    assert kings_ambiguous.status == "unavailable"
    assert "ambiguous/unverified" in (kings_ambiguous.message or "")

    john_gap = service.build_word_study(
        {"book": "John", "chapter": 7, "start_verse": 53}
    )
    assert john_gap.status == "unavailable"
    assert "edition_gap:present_in_macula_absent_from_morphgnt" in (
        john_gap.message or ""
    )
    assert "Coverage difference" in (john_gap.message or "")

    rejected_study = service.build_word_study(
        {"book": "Luke", "chapter": 23, "start_verse": 42, "word_position": 8}
    )
    assert rejected_study.status == "unavailable"
    assert rejected_study.strongs_number is None
    assert "incompatible_strongs_mapping:G1519" in (rejected_study.message or "")

    autos_study = service.build_word_study(
        {"book": "Matthew", "chapter": 1, "start_verse": 18, "word_position": 19}
    )
    assert autos_study.status == "complete"
    assert autos_study.strongs_number == "G848"
    assert autos_study.source_lemma == "αὐτός"
    assert autos_study.dictionary_lemma == "αὑτοῦ"
    assert autos_study.lemma_compatibility == "cross_source_reflexive_autos"


def test_redistribution_notice_matches_pinned_sources_and_dockerfile():
    data_license = (ROOT / "framework/lexical/database/DATA-LICENSE.md").read_text(
        encoding="utf-8"
    )
    assert "CC BY-SA 4.0" in data_license
    assert "3d15126fb1ef74867fc1434be1942e837932691f" in data_license
    assert "21c9add13bc727d3a951361778e97e3ff7afd1ce" in data_license
    assert "0acd2f251c2d35ff8db2dece4e0593979d3ac223" in data_license
    assert "aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d" in data_license
    assert "8423afe47b9e8f24b7772e808af45c7159a6fe7e" in data_license
    assert "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" in data_license
    assert "Public Domain -- Copy Freely" in data_license
    assert "Tauber, J. K." in data_license
    assert "MACULA Greek Linguistic Datasets" in data_license
    assert "Statement of changes" in data_license
    assert "CC-BY-SA-4.0" in (ROOT / "LICENSE-CONTENT").read_text(encoding="utf-8")

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--greek-dictionary /tmp/bhf-lexical-sources/strongs/greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml" in dockerfile
    assert "--greek-license \"Public Domain -- Copy Freely" in dockerfile
    assert "Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb" in dockerfile
    assert "MorphGNT: SBLGNT Edition, Version 6.12" in dockerfile
    assert "Open Scriptures Hebrew Bible Project" not in dockerfile
    assert '--attribution "Open Scriptures Hebrew Bible Project"' not in dockerfile
    for revision in (
        "3d15126fb1ef74867fc1434be1942e837932691f",
        "21c9add13bc727d3a951361778e97e3ff7afd1ce",
        "0acd2f251c2d35ff8db2dece4e0593979d3ac223",
        "aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d",
        "8423afe47b9e8f24b7772e808af45c7159a6fe7e",
    ):
        assert revision in dockerfile
        assert revision in data_license

    vercelignore = (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()
    assert "/framework/lexical/database/lexicon.sqlite" in vercelignore
    assert "/framework/lexical/database/lexicon.sqlite.gz" not in vercelignore


def test_logical_hash_is_independent_of_volatile_build_timestamps(tmp_path: Path):
    hebrew, _ = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(
        hebrew=hebrew,
        output=database,
        hebrew_revision="a" * 40,
    )
    import_verse_tokens(
        database,
        source=_source("Hebrew fixture"),
        verse_words=[
            {
                "book": "Psalms",
                "chapter": 23,
                "verse": 6,
                "word_position": 3,
                "language": "hebrew",
                "surface_form": "וָ/חֶסֶד",
                "lemma": "חֶסֶד",
                "strongs_number": "H2617",
                "morphology_code": "HC/Ncmsa",
            }
        ],
    )
    build_word_forms(database)
    first = compute_logical_hash(database)
    connection = sqlite3.connect(database)
    try:
        connection.execute(
            "UPDATE lexical_sources SET imported_at = '2099-01-01T00:00:00+00:00', "
            "retrieved_at = '2099-01-01T00:00:00+00:00', source_file = '/different/path.xml'"
        )
        connection.execute(
            "UPDATE lexical_entries SET created_at = '2099-01-01T00:00:00+00:00'"
        )
        connection.commit()
    finally:
        connection.close()
    second = compute_logical_hash(database)
    assert second["logical_sha256"] == first["logical_sha256"]

    connection = sqlite3.connect(database)
    try:
        connection.execute(
            "UPDATE verse_words SET surface_form = 'שָׁלוֹם' WHERE book = 'Psalms'"
        )
        connection.commit()
    finally:
        connection.close()
    third = compute_logical_hash(database)
    assert third["logical_sha256"] != first["logical_sha256"]


def test_logical_hash_excludes_runtime_dataset_identity_metadata(tmp_path: Path):
    hebrew, _ = _hebrew_fixture(tmp_path)
    database = tmp_path / "lexicon.sqlite"
    build_lexicon_database(
        hebrew=hebrew,
        output=database,
        hebrew_revision="a" * 40,
    )
    before = compute_logical_hash(database)
    stamped = stamp_dataset_identity(database)
    assert stamped == before["logical_sha256"]
    connection = sqlite3.connect(database)
    try:
        value = connection.execute(
            "SELECT value FROM lexical_metadata WHERE key = ?",
            (DATASET_LOGICAL_SHA256_KEY,),
        ).fetchone()[0]
    finally:
        connection.close()
    assert value == stamped
    after = compute_logical_hash(database)
    assert after["logical_sha256"] == before["logical_sha256"]
    assert after["tables"]["lexical_metadata"] == before["tables"]["lexical_metadata"]


def test_hash_source_paths_is_reproducible_without_git_metadata(tmp_path: Path):
    first = tmp_path / "checkout-a" / "wlc"
    second = tmp_path / "different-root" / "nested" / "wlc"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    files = {
        "Gen.xml": "<osis><verse osisID=\"Gen.1.1\" /></osis>",
        "Exod.xml": "<osis><verse osisID=\"Exod.1.1\" /></osis>",
    }
    for name, content in files.items():
        (first / name).write_text(content, encoding="utf-8")
        (second / name).write_text(content, encoding="utf-8")
    for checkout in (first, second):
        (checkout / ".git").mkdir()
        (checkout / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (checkout / ".git" / "config").write_text("[remote]\n", encoding="utf-8")

    first_files = [first / name for name in files]
    second_files = [second / name for name in files]
    first_hash = hash_source_paths(first_files)
    second_hash = hash_source_paths(second_files)
    assert first_hash == second_hash
    # Directory hashing must exclude .git metadata and keep relative paths.
    assert hash_source_paths([first]) == first_hash
    # Changing Git metadata must not change the source content hash.
    (first / ".git" / "HEAD").write_text("different commit\n", encoding="utf-8")
    assert hash_source_paths([first]) == first_hash
    assert hash_source_paths(first_files) == first_hash
    # Relative path content participates in the hash, not only the file name.
    (first / "Gen.xml").write_text(files["Exod.xml"], encoding="utf-8")
    (first / "Exod.xml").write_text(files["Gen.xml"], encoding="utf-8")
    assert hash_source_paths(first_files) != first_hash


def test_runtime_replaces_same_schema_outdated_dataset_using_packaged_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    packaged_database, archive, runtime_dir = _write_extractable_archive(tmp_path)
    manifest_path = archive.with_name("lexicon.manifest.json")
    _install_extraction_paths(monkeypatch, packaged_database, archive, runtime_dir)
    runtime_path = runtime_dir / "lexicon.sqlite"
    runtime_dir.mkdir(parents=True)

    # Same schema version, required tables, and integrity, but outdated dataset.
    _write_extractable_database(runtime_path)
    connection = sqlite3.connect(runtime_path)
    try:
        connection.execute(
            "INSERT INTO lexical_metadata (key, value) VALUES (?, ?)",
            (DATASET_LOGICAL_SHA256_KEY, "stale-dataset-hash"),
        )
        connection.commit()
    finally:
        connection.close()

    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "logical_sha256": "new-dataset-hash",
            }
        ),
        encoding="utf-8",
    )
    # The packaged archive itself must match the manifest before it can replace
    # a stale runtime database.
    with pytest.raises(ValueError, match="failed integrity verification"):
        bundled_lexical_database_path()
    assert not runtime_path.exists()

    # Stamp the packaged database with the manifest identity and rebuild the
    # archive.  The outdated same-schema runtime database must be replaced.
    source_database = tmp_path / "source.sqlite"
    _write_extractable_database(source_database)
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": SCHEMA_VERSION,
                "logical_sha256": stamp_dataset_identity(source_database),
            }
        ),
        encoding="utf-8",
    )
    archive.write_bytes(gzip.compress(source_database.read_bytes(), mtime=0))
    _write_extractable_database(runtime_path)
    connection = sqlite3.connect(runtime_path)
    try:
        connection.execute(
            "INSERT INTO lexical_metadata (key, value) VALUES (?, ?)",
            (DATASET_LOGICAL_SHA256_KEY, "stale-dataset-hash"),
        )
        connection.commit()
    finally:
        connection.close()

    recovered = bundled_lexical_database_path()
    assert recovered == runtime_path
    connection = sqlite3.connect(runtime_path)
    try:
        value = connection.execute(
            "SELECT value FROM lexical_metadata WHERE key = ?",
            (DATASET_LOGICAL_SHA256_KEY,),
        ).fetchone()[0]
        assert value != "stale-dataset-hash"
        assert value == json.loads(manifest_path.read_text(encoding="utf-8"))["logical_sha256"]
    finally:
        connection.close()

    # A runtime database that lacks the identity row is also rejected as stale.
    lexical_service._VERIFIED_RUNTIME_DATABASES.clear()
    connection = sqlite3.connect(runtime_path)
    try:
        connection.execute(
            "DELETE FROM lexical_metadata WHERE key = ?",
            (DATASET_LOGICAL_SHA256_KEY,),
        )
        connection.commit()
    finally:
        connection.close()
    recovered = bundled_lexical_database_path()
    assert recovered == runtime_path
    connection = sqlite3.connect(runtime_path)
    try:
        value = connection.execute(
            "SELECT value FROM lexical_metadata WHERE key = ?",
            (DATASET_LOGICAL_SHA256_KEY,),
        ).fetchone()[0]
        assert value == json.loads(manifest_path.read_text(encoding="utf-8"))["logical_sha256"]
    finally:
        connection.close()


def test_packaged_corpus_kjv_and_asv_versification_coverage(packaged_database: Path):
    kjv_books = (
        "Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy", "Joshua",
        "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings", "2 Kings",
        "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther", "Job",
        "Psalms", "Proverbs", "Ecclesiastes", "Song of Songs", "Isaiah",
        "Jeremiah", "Lamentations", "Ezekiel", "Daniel", "Hosea", "Joel",
        "Amos", "Obadiah", "Jonah", "Micah", "Nahum", "Habakkuk", "Zephaniah",
        "Haggai", "Zechariah", "Malachi", "Matthew", "Mark", "Luke", "John",
        "Acts", "Romans", "1 Corinthians", "2 Corinthians", "Galatians",
        "Ephesians", "Philippians", "Colossians", "1 Thessalonians",
        "2 Thessalonians", "1 Timothy", "2 Timothy", "Titus", "Philemon",
        "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John", "3 John",
        "Jude", "Revelation",
    )
    kjv_rows = json.loads(
        (ROOT / "bhf_agent/data/kjv_bible.json").read_text(encoding="utf-8")
    )["resultset"]["row"]
    kjv_references = {
        (
            kjv_books[int(row["field"][1]) - 1],
            int(row["field"][2]),
            int(row["field"][3]),
        )
        for row in kjv_rows
    }
    asv_references = set()
    for book in json.loads(
        (ROOT / "bhf_agent/data/asv_bible.json").read_text(encoding="utf-8")
    )["books"]:
        for chapter in book["chapters"]:
            for verse in chapter["verses"]:
                asv_references.add(
                    (
                        str(book["name"]),
                        int(verse.get("chapter") or chapter["chapter"]),
                        int(verse["verse"]),
                    )
                )
    assert len(kjv_references) == 31_103
    assert len(asv_references) == 31_103
    assert kjv_references == asv_references

    connection = sqlite3.connect(packaged_database)
    try:
        mapped_english = {
            (row[0], int(row[1]), int(row[2]))
            for row in connection.execute(
                "SELECT DISTINCT book, english_chapter, english_verse "
                "FROM verse_map WHERE english_chapter > 0"
            ).fetchall()
        }
        token_verses = {
            (row[0], int(row[1]), int(row[2]))
            for row in connection.execute(
                "SELECT DISTINCT book, chapter, verse FROM verse_words"
            ).fetchall()
        }
        mapped_token_verses = {
            (row[0], int(row[1]), int(row[2]))
            for row in connection.execute(
                "SELECT DISTINCT book, token_chapter, token_verse FROM verse_map"
            ).fetchall()
        }
        full_partial_pairs = connection.execute(
            """
            SELECT DISTINCT a.book, a.english_chapter, a.english_verse,
                   a.relationship, b.relationship
            FROM verse_map AS a
            JOIN verse_map AS b
              ON a.book = b.book
             AND a.english_chapter = b.english_chapter
             AND a.english_verse = b.english_verse
             AND a.rowid != b.rowid
            WHERE a.mapping_type = 'full' AND b.mapping_type = 'partial'
            """
        ).fetchall()
        no_equivalent = connection.execute(
            "SELECT COUNT(*) FROM verse_map WHERE relationship = 'no_equivalent'"
        ).fetchone()[0]
        ambiguous = connection.execute(
            "SELECT COUNT(*) FROM verse_map WHERE relationship = 'ambiguous'"
        ).fetchone()[0]
        partial_rows = connection.execute(
            "SELECT COUNT(*) FROM verse_map WHERE relationship = 'partial'"
        ).fetchone()[0]
        split_rows = connection.execute(
            "SELECT COUNT(*) FROM verse_map WHERE relationship = 'split'"
        ).fetchone()[0]
        merged_rows = connection.execute(
            "SELECT COUNT(*) FROM verse_map WHERE relationship = 'merged'"
        ).fetchone()[0]
    finally:
        connection.close()

    assert mapped_english == kjv_references
    assert mapped_english == asv_references
    assert token_verses <= mapped_token_verses
    assert full_partial_pairs == [("Revelation", 13, 1, "merged", "merged")]
    assert no_equivalent == 31
    assert ambiguous == 4
    assert partial_rows == 5
    assert split_rows == 6
    assert merged_rows == 10

    service = WordStudyService(repository=LexiconRepository(packaged_database))
    nehemiah_68 = service.build_word_study(
        {"book": "Nehemiah", "chapter": 7, "start_verse": 68}
    )
    assert nehemiah_68.status == "unavailable"
    assert "no-equivalent" in (nehemiah_68.message or "")
    assert (
        "edition_gap:source_token_at_reference_maps_to_other_english_verse"
        in (nehemiah_68.message or "")
    )
    nehemiah_69 = service.build_word_study(
        {"book": "Nehemiah", "chapter": 7, "start_verse": 69, "word_position": 1}
    )
    assert nehemiah_69.status == "complete"
    assert nehemiah_69.surface_form == "גְּמַלִּ֕ים"

    # Every verified partial/split/merged/ambiguous reference must not resolve
    # as a silent one-to-one identity or false direct-token equivalence.
    for reference in (
        ("1 Kings", 18, 33),
        ("1 Kings", 18, 34),
        ("1 Kings", 20, 2),
        ("1 Kings", 20, 3),
        ("1 Kings", 22, 21),
        ("1 Kings", 22, 22),
        ("1 Kings", 22, 43),
        ("1 Kings", 22, 44),
        ("Isaiah", 63, 19),
        ("Isaiah", 64, 1),
        ("Psalms", 13, 5),
        ("Psalms", 13, 6),
        ("Psalms", 51, 2),
        ("Psalms", 51, 3),
        ("2 Corinthians", 13, 12),
        ("2 Corinthians", 13, 13),
        ("Acts", 19, 40),
        ("Acts", 19, 41),
        ("Revelation", 12, 18),
        ("Revelation", 13, 1),
    ):
        result = service.build_word_study(
            {
                "book": reference[0],
                "chapter": reference[1],
                "start_verse": reference[2],
            }
        )
        assert result.status in {"ambiguous", "unavailable"}, reference
        assert result.strongs_number is None, reference

    # KJV/ASV gap references must remain explicit no-equivalent states.
    for reference in (
        ("John", 7, 53),
        ("John", 8, 1),
        ("John", 5, 4),
        ("Matthew", 17, 21),
        ("Romans", 16, 25),
    ):
        result = service.build_word_study(
            {
                "book": reference[0],
                "chapter": reference[1],
                "start_verse": reference[2],
            }
        )
        assert result.status == "unavailable", reference
        assert "no-equivalent" in (result.message or ""), reference


def test_packaged_corpus_rejected_mapping_tokens_never_expose_dictionary_identity(
    packaged_database: Path,
):
    connection = sqlite3.connect(packaged_database)
    connection.row_factory = sqlite3.Row
    try:
        rejected_tokens = connection.execute(
            "SELECT * FROM verse_words "
            "WHERE resolution_reason LIKE 'incompatible_strongs_mapping:%' "
            "ORDER BY book, chapter, verse, word_position"
        ).fetchall()
        rejected_word_forms = connection.execute(
            "SELECT COUNT(*) FROM word_forms "
            "WHERE resolution_reason LIKE 'incompatible_strongs_mapping:%' "
            "AND resolution_status = 'source_gap' "
            "AND (strongs_number IS NOT NULL OR lexicon_entry_id IS NOT NULL "
            "OR dictionary_lemma IS NOT NULL)"
        ).fetchone()[0]
    finally:
        connection.close()

    assert len(rejected_tokens) == 109
    assert rejected_word_forms == 0
    for token in rejected_tokens:
        assert token["resolution_status"] == "source_gap"
        assert token["strongs_number"] is None
        assert token["lexicon_entry_id"] is None
        assert token["dictionary_lemma"] is None
        assert str(token["lemma_compatibility"]).startswith("rejected:")

    service = WordStudyService(repository=LexiconRepository(packaged_database))
    for token in rejected_tokens:
        selected = service.build_word_study(
            {
                "book": token["book"],
                "chapter": token["chapter"],
                "start_verse": token["verse"],
                "word_position": token["word_position"],
            }
        )
        assert selected.status == "unavailable", (token["book"], token["verse"])
        assert selected.strongs_number is None
        assert "incompatible_strongs_mapping:" in (selected.message or "")
        verse_result = service.build_word_study(
            {
                "book": token["book"],
                "chapter": token["chapter"],
                "start_verse": token["verse"],
            }
        )
        if verse_result.status == "ambiguous":
            for word in verse_result.ambiguities or []:
                if (
                    word.position == token["word_position"]
                    and word.surface_form == token["surface_form"]
                ):
                    assert word.strongs_number is None
                    assert not word.to_dict().get("gloss")


def _write_extractable_database(
    path: Path,
    *,
    schema_version: int = SCHEMA_VERSION,
    drop_table: str | None = None,
) -> None:
    connection = sqlite3.connect(path)
    try:
        ensure_lexical_schema(connection)
        if drop_table:
            connection.execute(f"DROP TABLE {drop_table}")
        connection.execute(f"PRAGMA user_version = {schema_version}")
        connection.commit()
    finally:
        connection.close()


def _write_extractable_archive(tmp_path: Path) -> tuple[Path, Path, Path]:
    packaged_dir = tmp_path / "packaged"
    packaged_dir.mkdir()
    packaged_database = packaged_dir / "lexicon.sqlite"
    archive = packaged_dir / "lexicon.sqlite.gz"
    source = tmp_path / "source.sqlite"
    _write_extractable_database(source)
    archive.write_bytes(gzip.compress(source.read_bytes(), mtime=0))
    return packaged_database, archive, tmp_path / "runtime"


def _install_extraction_paths(
    monkeypatch: pytest.MonkeyPatch,
    packaged_database: Path,
    archive: Path,
    runtime_dir: Path,
) -> None:
    monkeypatch.setattr(
        lexical_service,
        "DEFAULT_LEXICAL_DATABASE_PATH",
        str(packaged_database),
    )
    monkeypatch.setattr(
        lexical_service,
        "PACKAGED_LEXICAL_DATABASE_ARCHIVE_PATH",
        archive,
    )
    monkeypatch.setenv("BHF_DATA_DIR", str(runtime_dir))
    monkeypatch.delenv("BHF_LEXICAL_DATABASE_PATH", raising=False)


def test_bundled_database_extraction_integrity_recovery_and_interrupted_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    packaged_database, archive, runtime_dir = _write_extractable_archive(tmp_path)
    _install_extraction_paths(monkeypatch, packaged_database, archive, runtime_dir)

    runtime_path = bundled_lexical_database_path()
    assert runtime_path == runtime_dir / "lexicon.sqlite"
    assert runtime_path.is_file()
    assert not packaged_database.exists()
    connection = sqlite3.connect(runtime_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        connection.close()

    # A corrupt existing runtime database must be detected and replaced.
    runtime_path.write_bytes(b"corrupt")
    recovered = bundled_lexical_database_path()
    assert recovered == runtime_path
    connection = sqlite3.connect(runtime_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        connection.close()

    # A stale schema version must be rematerialized.
    connection = sqlite3.connect(runtime_path)
    try:
        connection.execute("PRAGMA user_version = 3")
        connection.commit()
    finally:
        connection.close()
    recovered = bundled_lexical_database_path()
    connection = sqlite3.connect(recovered)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        connection.close()

    # A v4 file missing required tables must be rejected and replaced.
    connection = sqlite3.connect(runtime_path)
    try:
        connection.execute("DROP TABLE lexical_coverage_gaps")
        connection.commit()
    finally:
        connection.close()
    recovered = bundled_lexical_database_path()
    connection = sqlite3.connect(recovered)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert "lexical_coverage_gaps" in tables
    finally:
        connection.close()

    # Orphan temp files from an interrupted extraction are removed on recovery.
    orphan = runtime_dir / ".lexicon.interrupted.sqlite"
    orphan.write_bytes(b"partial")
    runtime_path.unlink()
    recovered = bundled_lexical_database_path()
    assert recovered.is_file()
    assert not orphan.exists()

    # An interrupted copy fails cleanly, removes its temp file, and leaves no
    # partial runtime database; the next call recovers.
    original_copy = lexical_service.shutil.copyfileobj

    def interrupted_copy(source, destination, *args, **kwargs):
        destination.write(source.read(16))
        destination.flush()
        raise OSError("simulated interrupted extraction")

    runtime_path.unlink()
    monkeypatch.setattr(lexical_service.shutil, "copyfileobj", interrupted_copy)
    with pytest.raises(OSError, match="simulated interrupted extraction"):
        bundled_lexical_database_path()
    assert not runtime_path.exists()
    assert not list(runtime_dir.glob(".lexicon.*.sqlite"))
    monkeypatch.setattr(lexical_service.shutil, "copyfileobj", original_copy)
    assert bundled_lexical_database_path().is_file()

    # A corrupt archive fails without leaving a runtime database; restoring the
    # archive allows deterministic recovery.
    runtime_path.unlink()
    archive.write_bytes(b"not a gzip archive")
    with pytest.raises((OSError, EOFError, ValueError)):
        bundled_lexical_database_path()
    assert not runtime_path.exists()
    assert not list(runtime_dir.glob(".lexicon.*.sqlite"))
    source = tmp_path / "source.sqlite"
    archive.write_bytes(gzip.compress(source.read_bytes(), mtime=0))
    recovered = bundled_lexical_database_path()
    assert recovered.is_file()


def test_bundled_database_concurrent_initialization_is_single_and_atomic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    packaged_database, archive, runtime_dir = _write_extractable_archive(tmp_path)
    _install_extraction_paths(monkeypatch, packaged_database, archive, runtime_dir)
    original_copy = lexical_service.shutil.copyfileobj
    copy_calls = []
    counter_lock = threading.Lock()

    def counting_copy(source, destination, *args, **kwargs):
        with counter_lock:
            copy_calls.append(1)
        time.sleep(0.1)
        return original_copy(source, destination, *args, **kwargs)

    monkeypatch.setattr(lexical_service.shutil, "copyfileobj", counting_copy)
    barrier = threading.Barrier(6)
    results: list[Path] = []
    errors: list[BaseException] = []

    def worker() -> None:
        barrier.wait()
        try:
            results.append(bundled_lexical_database_path())
        except BaseException as exc:  # pragma: no cover - failure reporting
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert len(results) == 6
    assert set(results) == {runtime_dir / "lexicon.sqlite"}
    assert sum(copy_calls) == 1
    assert not list(runtime_dir.glob(".lexicon.*.sqlite"))

    # Cross-process concurrent initialization also extracts once and produces
    # an integrity-verified runtime database.
    process_runtime = tmp_path / "process-runtime"
    process_counter = tmp_path / "process-counter.txt"
    script = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "import framework.lexical.service as service\n"
        "packaged = Path(sys.argv[1])\n"
        "archive = Path(sys.argv[2])\n"
        "counter = Path(sys.argv[3])\n"
        "service.DEFAULT_LEXICAL_DATABASE_PATH = str(packaged)\n"
        "service.PACKAGED_LEXICAL_DATABASE_ARCHIVE_PATH = archive\n"
        "original = service.shutil.copyfileobj\n"
        "def slow(source, destination, *args, **kwargs):\n"
        "    with counter.open('a', encoding='utf-8') as handle:\n"
        "        handle.write('copy\\n')\n"
        "    time.sleep(0.2)\n"
        "    return original(source, destination, *args, **kwargs)\n"
        "service.shutil.copyfileobj = slow\n"
        "print(service.bundled_lexical_database_path())\n"
    )
    environment = os.environ.copy()
    for name in tuple(environment):
        if name.startswith("BHF_"):
            environment.pop(name)
    environment["BHF_DATA_DIR"] = str(process_runtime)
    processes = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                script,
                str(packaged_database),
                str(archive),
                str(process_counter),
            ],
            cwd=ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    outputs = [process.communicate(timeout=60) for process in processes]
    assert all(process.returncode == 0 for process in processes), outputs
    assert all(process_runtime.joinpath("lexicon.sqlite").as_posix() in stdout for stdout, _ in outputs)
    assert process_counter.read_text(encoding="utf-8").splitlines() == ["copy"]
    connection = sqlite3.connect(process_runtime / "lexicon.sqlite")
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        connection.close()
