"""Shared SQLite schema and migrations for the standalone lexical engine."""

from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 3

SCHEMA_SQL = """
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
    morphology_json TEXT NOT NULL DEFAULT '{}',
    lexicon_entry_id INTEGER,
    source TEXT,
    source_word_id TEXT,
    normalized_lemma_exact TEXT NOT NULL DEFAULT '',
    strongs_source TEXT,
    resolution_status TEXT NOT NULL DEFAULT '',
    resolution_reason TEXT,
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
    morphology_json TEXT NOT NULL DEFAULT '{}',
    lexicon_entry_id INTEGER,
    source TEXT,
    normalized_lemma_exact TEXT NOT NULL DEFAULT '',
    strongs_source TEXT,
    resolution_status TEXT NOT NULL DEFAULT '',
    resolution_reason TEXT,
    FOREIGN KEY (lexicon_entry_id) REFERENCES lexical_entries(id) ON DELETE SET NULL,
    UNIQUE (book, chapter, verse, word_position, language)
);

CREATE TABLE IF NOT EXISTS verse_map (
    book TEXT NOT NULL,
    token_chapter INTEGER NOT NULL,
    token_verse INTEGER NOT NULL,
    english_chapter INTEGER NOT NULL,
    english_verse INTEGER NOT NULL,
    mapping_type TEXT NOT NULL DEFAULT 'full',
    source TEXT NOT NULL,
    source_word_id TEXT,
    PRIMARY KEY (book, token_chapter, token_verse, english_chapter, english_verse, source)
);

CREATE TABLE IF NOT EXISTS lexical_builds (
    id INTEGER PRIMARY KEY,
    schema_version INTEGER NOT NULL,
    built_at TEXT NOT NULL,
    build_digest TEXT NOT NULL,
    source_digests TEXT NOT NULL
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
CREATE INDEX IF NOT EXISTS idx_word_forms_source_word
    ON word_forms(source_word_id);
CREATE INDEX IF NOT EXISTS idx_verse_words_reference
    ON verse_words(book, chapter, verse);
CREATE INDEX IF NOT EXISTS idx_verse_words_reference_position
    ON verse_words(book, chapter, verse, word_position);
CREATE INDEX IF NOT EXISTS idx_verse_words_strongs
    ON verse_words(strongs_number);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_lemma
    ON verse_words(language, normalized_lemma);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_exact_lemma
    ON verse_words(language, normalized_lemma_exact);
CREATE INDEX IF NOT EXISTS idx_verse_words_language_status
    ON verse_words(language, resolution_status);
CREATE INDEX IF NOT EXISTS idx_verse_words_source_word
    ON verse_words(source_word_id);
CREATE INDEX IF NOT EXISTS idx_verse_map_english
    ON verse_map(book, english_chapter, english_verse);
"""

# Columns added after schema version 2. ``ensure_lexical_schema`` adds them to
# older local databases in place so imports remain idempotent.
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
    ],
    "verse_words": [
        ("normalized_lemma_exact", "TEXT NOT NULL DEFAULT ''"),
        ("strongs_source", "TEXT"),
        ("resolution_status", "TEXT NOT NULL DEFAULT ''"),
        ("resolution_reason", "TEXT"),
    ],
}


def ensure_lexical_schema(connection: sqlite3.Connection) -> None:
    """Create missing lexical tables/columns and update the schema version."""

    connection.executescript(SCHEMA_SQL)
    for table, columns in _ADDED_COLUMNS.items():
        existing = {
            str(row[1])
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for name, definition in columns:
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE {table} ADD COLUMN {name} {definition}"
                )
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
