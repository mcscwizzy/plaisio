import gzip
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

from bhf_agent.lexicon import LexiconRepository, WordStudyService
from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
)
from framework.lexical import lookup_word
from framework.lexical.repository import LexicalRepository
from framework.lexical.tools.build_lexicon_database import (
    DEFAULT_OUTPUT,
    build_lexicon_database,
)
from framework.lexical.tools.build_word_forms import build_word_forms
from framework.lexical.tools.coverage_report import coverage_report
from framework.lexical.tools.import_greek_strongs import import_greek_strongs
from framework.lexical.tools.import_verse_map import import_verse_map, read_verse_map
from framework.lexical.tools.import_verse_tokens import import_verse_tokens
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
    result = import_verse_map(database, verse_map_path=verse_map, revision="c" * 40)
    assert result["verse_map"] == 3

    service = WordStudyService(database_path=database)
    psalm = service.build_word_study(
        {
            "book": "Psalms",
            "chapter": 51,
            "start_verse": 1,
            "word_position": 1,
        }
    )
    assert psalm.status == "complete"
    assert psalm.strongs_number == "H2603"
    assert psalm.morphology["conjugation"] == "imperative"
    assert psalm.morphology["person"] == "second"
    assert psalm.morphology["suffixes"][0]["person"] == "first"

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
    assert report["verse_words"] == 444_339
    assert report["word_forms"] == 136_141
    assert report["unresolved_token_strongs"] == 0
    assert report["unresolved_token_lemmas"] == 7
    assert report["unresolved_lemma_only_tokens"] == 7
    assert report["unresolved_lemma_only_by_table"]["verse_words"] == 7
    assert report["unresolved_lemma_only_by_table"]["word_forms"] == 5
    assert report["tokens_missing_resolution_status"] == 0
    assert report["tokens_invalid_language"] == 0
    assert report["sources_non_pinned_revision"] == 0
    assert report["source_provenance_complete"] is True

    coverage = report["token_coverage_by_language"]
    assert coverage["hebrew"]["tokens"] == 301_837
    assert coverage["hebrew"]["resolved"] == 295_957
    assert coverage["hebrew"]["prefix_or_particle"] == 5_880
    assert coverage["aramaic"]["tokens"] == 4_948
    assert coverage["aramaic"]["resolved"] == 4_851
    assert coverage["aramaic"]["prefix_or_particle"] == 97
    assert coverage["greek"]["tokens"] == 137_554
    assert coverage["greek"]["stored_strongs"] == 137_547
    assert coverage["greek"]["resolved"] == 137_547
    assert coverage["greek"]["source_gap"] == 7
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
    assert psalm51.strongs_number == "H2603"
    assert [entry.strongs_number for entry in psalm51.lexical_entries] == ["H2603"]
    assert "H2603" not in [
        entry.strongs_number for entry in psalm51.homograph_entries
    ]
    assert psalm51.morphology["part_of_speech"] == "verb"
    assert psalm51.morphology["conjugation"] == "imperative"
    assert psalm51.morphology["person"] == "second"
    assert psalm51.morphology["gender"] == "masculine"
    assert psalm51.morphology["number"] == "singular"
    assert psalm51.morphology["suffixes"][0]["person"] == "first"
    assert psalm51.morphology["suffixes"][0]["number"] == "singular"

    english_psalm51 = service.build_word_study(
        {"book": "Psalms", "chapter": 51, "start_verse": 1, "word_position": 1}
    )
    assert english_psalm51.status == "complete"
    assert english_psalm51.strongs_number == "H2603"
    assert english_psalm51.surface_form == "חָנֵּ֣/נִי"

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
