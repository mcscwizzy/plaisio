"""Shared SQLite schema and migrations for the standalone lexical engine."""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 5

_VERSE_MAP_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS verse_map (
    book TEXT NOT NULL,
    token_chapter INTEGER NOT NULL,
    token_verse INTEGER NOT NULL,
    token_part TEXT NOT NULL DEFAULT '',
    english_chapter INTEGER NOT NULL,
    english_verse INTEGER NOT NULL,
    english_part TEXT NOT NULL DEFAULT '',
    mapping_type TEXT NOT NULL DEFAULT 'full',
    relationship TEXT NOT NULL DEFAULT 'full',
    mapping_origin TEXT NOT NULL DEFAULT 'verified_map',
    source TEXT NOT NULL,
    source_word_id TEXT,
    reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (
        book, token_chapter, token_verse, token_part,
        english_chapter, english_verse, english_part, source
    )
);
"""

SCHEMA_SQL = f"""
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS lexical_sources (
    source TEXT PRIMARY KEY,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    revision TEXT NOT NULL DEFAULT 'unspecified',
    imported_at TEXT NOT NULL,
    source_file TEXT NOT NULL,
    license_url TEXT NOT NULL DEFAULT '',
    redistribution_status TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS lexical_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lexical_entries (
    id INTEGER PRIMARY KEY,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT,
    lemma TEXT NOT NULL,
    transliteration TEXT,
    pronunciation TEXT,
    definition TEXT NOT NULL,
    short_definition TEXT,
    root TEXT,
    part_of_speech TEXT,
    morphology TEXT,
    semantic_domain TEXT,
    usage_notes TEXT,
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    created_at TEXT NOT NULL,
    normalized_lemma TEXT NOT NULL,
    normalized_transliteration TEXT,
    normalized_lemma_exact TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE INDEX IF NOT EXISTS idx_lexical_entries_language_strongs
    ON lexical_entries(language, strongs_number);
CREATE INDEX IF NOT EXISTS idx_lexical_entries_language_lemma
    ON lexical_entries(language, normalized_lemma);
CREATE INDEX IF NOT EXISTS idx_lexical_entries_language_unique_strongs
    ON lexical_entries(strongs_number);
CREATE INDEX IF NOT EXISTS idx_lexical_entries_language_transliteration
    ON lexical_entries(language, normalized_transliteration);
CREATE INDEX IF NOT EXISTS idx_lexical_entries_language_exact_lemma
    ON lexical_entries(language, normalized_lemma_exact);

CREATE TABLE IF NOT EXISTS word_forms (
    id INTEGER PRIMARY KEY,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    surface_form TEXT NOT NULL,
    normalized_form TEXT NOT NULL,
    lemma TEXT NOT NULL,
    normalized_lemma TEXT NOT NULL,
    transliteration TEXT,
    normalized_transliteration TEXT,
    strongs_number TEXT,
    morphology_code TEXT,
    morphology_json TEXT NOT NULL DEFAULT '{{}}',
    lexicon_entry_id INTEGER,
    source TEXT,
    source_word_id TEXT,
    normalized_lemma_exact TEXT NOT NULL DEFAULT '',
    strongs_source TEXT,
    resolution_status TEXT NOT NULL DEFAULT '',
    resolution_reason TEXT,
    source_lemma TEXT NOT NULL DEFAULT '',
    dictionary_lemma TEXT,
    lemma_compatibility TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (lexicon_entry_id) REFERENCES lexical_entries(id) ON DELETE SET NULL,
    UNIQUE (source, source_word_id)
);

CREATE TABLE IF NOT EXISTS verse_words (
    id INTEGER PRIMARY KEY,
    book TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    verse INTEGER NOT NULL,
    word_position INTEGER NOT NULL,
    source_word_id TEXT,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    surface_form TEXT NOT NULL,
    normalized_form TEXT NOT NULL,
    lemma TEXT NOT NULL,
    normalized_lemma TEXT NOT NULL,
    transliteration TEXT,
    normalized_transliteration TEXT,
    strongs_number TEXT,
    morphology_code TEXT,
    morphology_json TEXT NOT NULL DEFAULT '{{}}',
    lexicon_entry_id INTEGER,
    source TEXT,
    normalized_lemma_exact TEXT NOT NULL DEFAULT '',
    strongs_source TEXT,
    resolution_status TEXT NOT NULL DEFAULT '',
    resolution_reason TEXT,
    source_lemma TEXT NOT NULL DEFAULT '',
    dictionary_lemma TEXT,
    lemma_compatibility TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (lexicon_entry_id) REFERENCES lexical_entries(id) ON DELETE SET NULL,
    UNIQUE (book, chapter, verse, word_position, language)
);

{_VERSE_MAP_TABLE_SQL}

CREATE TABLE IF NOT EXISTS lexical_builds (
    id INTEGER PRIMARY KEY,
    schema_version INTEGER NOT NULL,
    built_at TEXT NOT NULL,
    build_digest TEXT NOT NULL,
    source_digests TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lexical_mapping_classifications (
    language TEXT NOT NULL,
    source_lemma TEXT NOT NULL,
    strongs_number TEXT NOT NULL,
    entry_lemma TEXT NOT NULL DEFAULT '',
    macula_lemma TEXT NOT NULL DEFAULT '',
    classification TEXT NOT NULL,
    compatibility TEXT NOT NULL CHECK (compatibility IN ('accepted', 'rejected')),
    token_count INTEGER NOT NULL DEFAULT 0,
    evidence TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (
        language, source_lemma, strongs_number, entry_lemma, macula_lemma
    )
);

CREATE TABLE IF NOT EXISTS lexical_coverage_gaps (
    book TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    verse INTEGER NOT NULL,
    language TEXT NOT NULL,
    source TEXT NOT NULL,
    present_in TEXT NOT NULL,
    absent_from TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL,
    PRIMARY KEY (book, chapter, verse, language, source)
);

CREATE INDEX IF NOT EXISTS idx_word_forms_language_lemma
    ON word_forms(language, normalized_lemma);
CREATE INDEX IF NOT EXISTS idx_word_forms_language_exact_lemma
    ON word_forms(language, normalized_lemma_exact);
CREATE INDEX IF NOT EXISTS idx_word_forms_language_form
    ON word_forms(language, normalized_form);
CREATE INDEX IF NOT EXISTS idx_word_forms_language_transliteration
    ON word_forms(language, normalized_transliteration);
CREATE INDEX IF NOT EXISTS idx_word_forms_strongs
    ON word_forms(strongs_number);
CREATE INDEX IF NOT EXISTS idx_word_forms_lexicon_entry
    ON word_forms(lexicon_entry_id);
CREATE INDEX IF NOT EXISTS idx_word_forms_language_strongs
    ON word_forms(language, strongs_number);
CREATE INDEX IF NOT EXISTS idx_verse_words_reference_position
    ON verse_words(book, chapter, verse, word_position);
CREATE INDEX IF NOT EXISTS idx_verse_words_strongs
    ON verse_words(strongs_number);
CREATE INDEX IF NOT EXISTS idx_verse_words_lexicon_entry
    ON verse_words(lexicon_entry_id);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_strongs
    ON verse_words(language, strongs_number);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_lemma
    ON verse_words(language, normalized_lemma);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_exact_lemma
    ON verse_words(language, normalized_lemma_exact);
CREATE INDEX IF NOT EXISTS idx_verse_map_english
    ON verse_map(book, english_chapter, english_verse);
CREATE INDEX IF NOT EXISTS idx_verse_map_token
    ON verse_map(book, token_chapter, token_verse);

CREATE TABLE IF NOT EXISTS lexical_expanded_entries (
    id TEXT PRIMARY KEY,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT NOT NULL,
    source TEXT NOT NULL,
    source_entry_id TEXT NOT NULL,
    source_label TEXT NOT NULL DEFAULT '',
    lemma TEXT NOT NULL DEFAULT '',
    transliteration TEXT NOT NULL DEFAULT '',
    part_of_speech TEXT NOT NULL DEFAULT '',
    definition TEXT NOT NULL DEFAULT '',
    short_gloss TEXT NOT NULL DEFAULT '',
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_senses (
    id TEXT PRIMARY KEY,
    expanded_entry_id TEXT NOT NULL,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT NOT NULL,
    source TEXT NOT NULL,
    sense_number TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    definition TEXT NOT NULL,
    source_locator TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    FOREIGN KEY (expanded_entry_id) REFERENCES lexical_expanded_entries(id) ON DELETE CASCADE,
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_sense_citations (
    id TEXT PRIMARY KEY,
    sense_id TEXT NOT NULL,
    expanded_entry_id TEXT NOT NULL,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT NOT NULL,
    book TEXT NOT NULL,
    chapter INTEGER NOT NULL,
    verse INTEGER NOT NULL,
    source_reference TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    FOREIGN KEY (sense_id) REFERENCES lexical_senses(id) ON DELETE CASCADE,
    FOREIGN KEY (expanded_entry_id) REFERENCES lexical_expanded_entries(id) ON DELETE CASCADE,
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_semantic_domains (
    id TEXT PRIMARY KEY,
    expanded_entry_id TEXT,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT NOT NULL,
    domain_code TEXT NOT NULL,
    domain_label TEXT NOT NULL,
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    source_revision TEXT NOT NULL,
    FOREIGN KEY (expanded_entry_id) REFERENCES lexical_expanded_entries(id) ON DELETE CASCADE,
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_relations (
    id TEXT PRIMARY KEY,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    strongs_number TEXT NOT NULL,
    related_language TEXT NOT NULL DEFAULT '',
    related_strongs_number TEXT NOT NULL DEFAULT '',
    related_lemma TEXT NOT NULL DEFAULT '',
    related_source_entry_id TEXT NOT NULL DEFAULT '',
    relation_type TEXT NOT NULL CHECK (relation_type IN ('root', 'related_lemma', 'morphological', 'lexical')),
    source_entry_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_morphology_explanations (
    id TEXT PRIMARY KEY,
    language TEXT NOT NULL CHECK (language IN ('hebrew', 'greek', 'aramaic')),
    code TEXT NOT NULL,
    code_system TEXT NOT NULL,
    source_explanation TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    license TEXT NOT NULL,
    attribution TEXT NOT NULL,
    UNIQUE (language, code, source),
    FOREIGN KEY (source) REFERENCES lexical_sources(source)
);

CREATE TABLE IF NOT EXISTS lexical_source_decisions (
    source TEXT PRIMARY KEY,
    upstream_url TEXT NOT NULL,
    revision TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('accepted', 'excluded')),
    license TEXT NOT NULL DEFAULT '',
    fields_imported TEXT NOT NULL DEFAULT '',
    fields_excluded TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_expanded_entries_language_strongs
    ON lexical_expanded_entries(language, strongs_number);
CREATE INDEX IF NOT EXISTS idx_lexical_senses_entry
    ON lexical_senses(expanded_entry_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_lexical_sense_citations_lookup
    ON lexical_sense_citations(language, strongs_number, book, chapter, verse);
CREATE INDEX IF NOT EXISTS idx_lexical_sense_citations_sense
    ON lexical_sense_citations(sense_id, book, chapter, verse);
CREATE INDEX IF NOT EXISTS idx_lexical_semantic_domains_lookup
    ON lexical_semantic_domains(language, strongs_number);
CREATE INDEX IF NOT EXISTS idx_lexical_relations_lookup
    ON lexical_relations(language, strongs_number, relation_type);
CREATE INDEX IF NOT EXISTS idx_lexical_morphology_lookup
    ON lexical_morphology_explanations(language, code);
"""

# Columns added after earlier schema versions. ``ensure_lexical_schema`` adds
# them to older local databases in place so imports remain idempotent.
_ADDED_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "lexical_sources": [
        ("license_url", "TEXT NOT NULL DEFAULT ''"),
        ("redistribution_status", "TEXT NOT NULL DEFAULT ''"),
        ("content_hash", "TEXT NOT NULL DEFAULT ''"),
        ("retrieved_at", "TEXT NOT NULL DEFAULT ''"),
    ],
    "lexical_entries": [
        ("normalized_lemma_exact", "TEXT NOT NULL DEFAULT ''"),
    ],
    "word_forms": [
        ("normalized_lemma_exact", "TEXT NOT NULL DEFAULT ''"),
        ("strongs_source", "TEXT"),
        ("resolution_status", "TEXT NOT NULL DEFAULT ''"),
        ("resolution_reason", "TEXT"),
        ("source_lemma", "TEXT NOT NULL DEFAULT ''"),
        ("dictionary_lemma", "TEXT"),
        ("lemma_compatibility", "TEXT NOT NULL DEFAULT ''"),
    ],
    "verse_words": [
        ("normalized_lemma_exact", "TEXT NOT NULL DEFAULT ''"),
        ("strongs_source", "TEXT"),
        ("resolution_status", "TEXT NOT NULL DEFAULT ''"),
        ("resolution_reason", "TEXT"),
        ("source_lemma", "TEXT NOT NULL DEFAULT ''"),
        ("dictionary_lemma", "TEXT"),
        ("lemma_compatibility", "TEXT NOT NULL DEFAULT ''"),
    ],
    "verse_map": [
        ("token_part", "TEXT NOT NULL DEFAULT ''"),
        ("english_part", "TEXT NOT NULL DEFAULT ''"),
        ("relationship", "TEXT NOT NULL DEFAULT 'full'"),
        ("mapping_origin", "TEXT NOT NULL DEFAULT 'verified_map'"),
        ("reason", "TEXT NOT NULL DEFAULT ''"),
    ],
}


def _column_names(connection: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row[1])
        for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
    }


def ensure_lexical_schema(connection: sqlite3.Connection) -> None:
    """Create missing lexical tables/columns and update the schema version."""

    # Older verse_map tables had no partial-verse segment columns and a primary
    # key that cannot hold both ``!a`` and ``!b`` rows for the same verse.
    # Rebuild that derived table before creating v4 indexes on it.
    tables = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    migrate_verse_map = False
    if "verse_map" in tables:
        existing_map_columns = _column_names(connection, "verse_map")
        migrate_verse_map = "token_part" not in existing_map_columns

    connection.executescript(SCHEMA_SQL)

    if migrate_verse_map:
        legacy_rows = connection.execute(
            """
            SELECT book, token_chapter, token_verse, english_chapter,
                   english_verse, mapping_type, source, source_word_id
            FROM verse_map
            """
        ).fetchall()
        connection.execute("ALTER TABLE verse_map RENAME TO verse_map_legacy_v3")
        connection.execute(_VERSE_MAP_TABLE_SQL)
        connection.executemany(
            """
            INSERT OR REPLACE INTO verse_map (
                book, token_chapter, token_verse, token_part,
                english_chapter, english_verse, english_part,
                mapping_type, relationship, mapping_origin, source,
                source_word_id, reason
            )
            VALUES (?, ?, ?, '', ?, ?, '', ?, 'full', 'verified_map', ?, ?, '')
            """,
            [
                (
                    row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7]
                )
                for row in legacy_rows
            ],
        )
        connection.execute("DROP TABLE verse_map_legacy_v3")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_verse_map_english "
            "ON verse_map(book, english_chapter, english_verse)"
        )

    for table, columns in _ADDED_COLUMNS.items():
        existing = _column_names(connection, table)
        for name, definition in columns:
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
                )
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
