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
    "Public Domain -- Copy Freely (strongsgreek.xml prologue at pinned revision); "
    "underlying Strong's Greek Dictionary (1890) public domain; repository has no "
    "separate LICENSE file and build.pl is GPL 3.0 (not imported)"
)
DEFAULT_LICENSE_URL = "https://github.com/openscriptures/strongs"
DEFAULT_ATTRIBUTION = (
    "Strong's Exhaustive Concordance (1890) by James Strong; XML e-text prepared "
    "by Ulrik Petersen (Open Scriptures strongs)"
)
DEFAULT_REDISTRIBUTION = (
    "Redistributable as public domain per XML prologue 'Public Domain -- Copy "
    "Freely'; retain XML e-text attribution; build.pl GPL 3.0 is not imported"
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
