"""Importer for Open Scriptures Hebrew lexical XML exports.

The pinned Open Scriptures HebrewLexicon readme releases these files under
CC BY 4.0 and states that the underlying BDB and Strong's Hebrew text is in
the public domain. Aramaic entries are marked ``xml:lang="arc"`` and are
imported with ``language = "aramaic"``.
"""

from __future__ import annotations

from pathlib import Path

from ._xml_common import import_xml


DEFAULT_SOURCE = "Open Scriptures Hebrew Lexicon"
DEFAULT_LICENSE = "CC BY 4.0"
DEFAULT_LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DEFAULT_ATTRIBUTION = "Open Scriptures Hebrew Bible Project"
DEFAULT_REDISTRIBUTION = (
    "Redistribution allowed with attribution; underlying BDB/Strong's text public domain"
)


def import_hebrew(
    path: str | Path,
    *,
    source: str = DEFAULT_SOURCE,
    license_name: str = DEFAULT_LICENSE,
    attribution: str = DEFAULT_ATTRIBUTION,
    source_url: str = "https://github.com/openscriptures/HebrewLexicon",
    revision: str | None = None,
    license_url: str = DEFAULT_LICENSE_URL,
    redistribution_status: str = DEFAULT_REDISTRIBUTION,
):
    return import_xml(
        path,
        language="hebrew",
        source=source,
        license_name=license_name,
        attribution=attribution,
        source_url=source_url,
        revision=revision,
        license_url=license_url,
        redistribution_status=redistribution_status,
    )
