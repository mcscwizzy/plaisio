"""Verified lexical dataset licensing, attribution, and redistribution notice.

The generated combined SQLite database is an adaptation containing:

* Open Scriptures Hebrew Bible / WLC morphology (CC BY 4.0),
* Open Scriptures Hebrew Lexicon / BDB / Strong's Hebrew (CC BY 4.0; underlying
  BDB and Strong's text public domain),
* Strong's Greek Dictionary XML e-text (XML prologue: "Public Domain -- Copy
  Freely"; build script GPL 3.0 is not imported),
* MorphGNT SBLGNT morphology/lemmatization (CC BY-SA 3.0) and SBLGNT text
  (official license endpoint now CC BY 4.0; the pinned MorphGNT README points
  to the SBLGNT license endpoint),
* MACULA Greek Strong's mapping fields (CC BY 4.0, Biblica, Inc./Clear Bible),
* Open Scriptures BrownDriverBriggs.xml + LexicalIndex.xml (CC BY 4.0;
  underlying BDB 1906 and Strong's Hebrew dictionary text public domain),
* STEPBible TBESG (CC BY 4.0, Tyndale House Cambridge and STEPBible.org;
  based on Abbott-Smith) for Greek expanded definitions and numbered senses,
* STEPBible TEHMC/TEGMC (CC BY 4.0, Tyndale House Cambridge and
  STEPBible.org) for morphology code expansions.

No permission-restricted STEPBible TBESH definitions or MACULA/MARBLE
semantic-domain fields are imported. Proprietary dictionaries (BDAG, HALOT,
TWOT, NIDNTT) are not imported.

Because the MorphGNT morphology is CC BY-SA 3.0, the combined database and its
archive are distributed under CC BY-SA 4.0 (a later version of the same
ShareAlike license, permitted by CC BY-SA 3.0). All upstream attributions and
a statement of changes are retained in the database and next to the archive.
"""

from __future__ import annotations

DATASET_LICENSE = "CC BY-SA 4.0"
DATASET_LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"

OSHB_ATTRIBUTION = (
    "Original work of the Open Scriptures Hebrew Bible available at "
    "https://github.com/openscriptures/morphhb"
)
HEBREW_LEXICON_ATTRIBUTION = "Open Scriptures Hebrew Bible Project"
STRONGS_GREEK_ATTRIBUTION = (
    "Strong's Exhaustive Concordance (1890) by James Strong; "
    "XML e-text prepared by Ulrik Petersen (Open Scriptures strongs)"
)
MORPHGNT_ATTRIBUTION = (
    "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition, Version 6.12, "
    "DOI 10.5281/zenodo.376200; SBLGNT copyright 2010 Society of Biblical "
    "Literature and Logos Bible Software"
)
MACULA_ATTRIBUTION = (
    "MACULA Greek Linguistic Datasets, available at "
    "https://github.com/Clear-Bible/macula-greek/"
)
BDB_ATTRIBUTION = "Open Scriptures Hebrew Bible Project (BDB and LexicalIndex)"
TBESG_ATTRIBUTION = (
    "Tyndale House Cambridge and STEPBible.org (TBESG, based on Abbott-Smith)"
)
MORPHOLOGY_EXPANSION_ATTRIBUTION = (
    "Tyndale House Cambridge and STEPBible.org (TEHMC/TEGMC morphology code expansions)"
)

DATASET_ATTRIBUTION = "\n".join(
    (
        "PLAISIO lexical SQLite database and archive (adapted dataset)",
        f"- {OSHB_ATTRIBUTION} [CC BY 4.0]",
        f"- {HEBREW_LEXICON_ATTRIBUTION} (Open Scriptures Hebrew Lexicon / "
        "BDB / Strong's Hebrew) [CC BY 4.0; underlying BDB/Strong's public domain]",
        f"- {STRONGS_GREEK_ATTRIBUTION} [Public Domain -- Copy Freely per XML prologue]",
        f"- {MORPHGNT_ATTRIBUTION} [morphology CC BY-SA 3.0; SBLGNT text CC BY 4.0]",
        f"- {MACULA_ATTRIBUTION} [CC BY 4.0]",
        f"- {BDB_ATTRIBUTION} (BrownDriverBriggs.xml + LexicalIndex.xml) "
        "[CC BY 4.0; underlying BDB/Strong's public domain]",
        f"- {TBESG_ATTRIBUTION} (TBESG) [CC BY 4.0]",
        f"- {MORPHOLOGY_EXPANSION_ATTRIBUTION} (TEHMC/TEGMC) [CC BY 4.0]",
    )
)

DATASET_CHANGES = (
    "Changes: converted XML/TSV sources into SQLite tables; normalized script "
    "and identity columns; derived word_forms; added verified verse_map "
    "relationships including partial, explicit ambiguous, same-reference "
    "no-equivalent edition gaps, and token-only rows; added "
    "Greek lemma compatibility classifications and explicit source_gap rows for "
    "incompatible MACULA Strong's assignments; added coverage-gap records for "
    "edition differences such as John 7:53-8:11. SBLGNT surface text, "
    "morphology, and lemmatization are imported from MorphGNT; MACULA supplies "
    "the strong/lemma mapping fields and surface-form compatibility evidence "
    "for token references, with no MACULA glosses, senses, semantic domains, "
    "or SBLGNT text; added LX5 expanded entries, source-numbered senses, "
    "source-cited contextual sense references, source word-group root and "
    "related-lemma relations, and deterministic morphology code expansions. "
    "Source senses and definitions are preserved separately by source. No "
    "semantic-domain dataset is imported (no license-cleared source); no "
    "permission-restricted STEPBible TBESH or MACULA/MARBLE fields and no "
    "proprietary dictionary content are included."
)

DATASET_REDISTRIBUTION_STATUS = (
    "Verified for redistribution under CC BY-SA 4.0 with upstream attributions "
    "and changes notice; see framework/lexical/database/DATA-LICENSE.md"
)
