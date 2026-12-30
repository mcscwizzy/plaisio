"""Declared schema versions for the universal podcast contracts."""

SCHEMA_VERSIONS = {
    "source-registry.schema.json": "1.0",
    "source.schema.json": "1.0",
    "episode.schema.json": "1.0",
    "proposal.schema.json": "1.0",
    "observation.schema.json": "1.0",
    "locator.schema.json": "1.0",
    "rights-decision.schema.json": "1.0",
    "public-artifact.schema.json": "1.0",
}

LEGACY_NAKED_BIBLE_ARCHIVE_SCHEMA_VERSION = "2.0"
LEGACY_NAKED_BIBLE_PUBLIC_SCHEMA_VERSION = "1.0"

__all__ = [
    "LEGACY_NAKED_BIBLE_ARCHIVE_SCHEMA_VERSION",
    "LEGACY_NAKED_BIBLE_PUBLIC_SCHEMA_VERSION",
    "SCHEMA_VERSIONS",
]
