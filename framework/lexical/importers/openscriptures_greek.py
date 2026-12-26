"""Importer for Open Scriptures Greek lexical XML exports.

At the pinned Open Scriptures ``strongs`` revision there is no LICENSE file for
the Greek XML data. The underlying Strong's Greek Dictionary (1890) text is in
the public domain; the repository's build script records GPL 3.0. The source
metadata preserves that uncertainty instead of claiming a different license.
"""

from __future__ import annotations

from pathlib import Path

from ._xml_common import import_xml


DEFAULT_SOURCE = "Open Scriptures Greek Lexicon"
DEFAULT_LICENSE = (
    "Public domain Strong's Greek Dictionary (1890) text; Open Scriptures XML "
    "edition license not stated at pinned revision (build script GPL 3.0)"
)
DEFAULT_LICENSE_URL = "https://github.com/openscriptures/strongs"
DEFAULT_ATTRIBUTION = (
    "Open Scriptures Project; Strong's Greek Dictionary XML edition by Ulrik Petersen"
)
DEFAULT_REDISTRIBUTION = (
    "Retain existing import; XML edition redistribution terms unverified"
)


def import_greek(
    path: str | Path,
    *,
    source: str = DEFAULT_SOURCE,
    license_name: str = DEFAULT_LICENSE,
    attribution: str = DEFAULT_ATTRIBUTION,
    source_url: str = "https://github.com/openscriptures/strongs",
    revision: str | None = None,
    license_url: str = DEFAULT_LICENSE_URL,
    redistribution_status: str = DEFAULT_REDISTRIBUTION,
):
    return import_xml(
        path,
        language="greek",
        source=source,
        license_name=license_name,
        attribution=attribution,
        source_url=source_url,
        revision=revision,
        license_url=license_url,
        redistribution_status=redistribution_status,
    )
