# Lexical dataset license and attribution

The generated lexical SQLite database (`lexicon.sqlite`), its compressed archive
(`lexicon.sqlite.gz`), and the LX4 source-rendering sidecar (`renderings.json.gz`
with `renderings.manifest.json`) are a combined adaptation distributed under the
**Creative Commons Attribution-ShareAlike 4.0 International license (CC BY-SA 4.0)**:
https://creativecommons.org/licenses/by-sa/4.0/

This combined-data license applies to the database and archive, not to the
PLAISIO application code. Source code remains under its repository license
(MIT where applicable); repository documentation/content remains under
`LICENSE-CONTENT` (CC BY 4.0). This notice is shipped next to the archive and
the same license, attribution, and change statements are stored in the
`lexical_metadata` and `lexical_sources` tables.

## Why the combined dataset is CC BY-SA 4.0

The database is an adaptation of several sources with different terms. The
MorphGNT SBLGNT morphology/lemmatization is licensed CC BY-SA 3.0. CC BY-SA 3.0
permits a later version of the same ShareAlike license, so the combined
database and archive are distributed under CC BY-SA 4.0 with all upstream
attributions and a statement of changes retained. The CC BY 4.0 and public
domain inputs are compatible with that distribution; their own attribution
requirements are retained below.

This conclusion applies only to the sources at the exact pinned revisions
below. It does not assume that a blanket repository license overrides upstream
terms.

## Pinned sources and attribution

| Source | Pinned revision | License at pinned revision | Attribution / notice |
| --- | --- | --- | --- |
| Open Scriptures Hebrew Bible (`morphhb`, WLC morphology and `VerseMap.xml`) | `3d15126fb1ef74867fc1434be1942e837932691f` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ | Original work of the Open Scriptures Hebrew Bible available at https://github.com/openscriptures/morphhb |
| Open Scriptures Hebrew Lexicon / BDB / Strong's Hebrew (`HebrewLexicon`) | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/; underlying BDB and Strong's text public domain | Open Scriptures Hebrew Bible Project |
| Strong's Greek Dictionary XML (`strongs`, `greek/StrongsGreekDictionaryXML_1.4/strongsgreek.xml`) | `0acd2f251c2d35ff8db2dece4e0593979d3ac223` | XML prologue: "Public Domain -- Copy Freely"; XML e-text prepared by Ulrik Petersen. The repository has no top-level LICENSE; its `build.pl` GPL 3.0 script is not imported. | Strong's Exhaustive Concordance (1890) by James Strong; XML e-text prepared by Ulrik Petersen (Open Scriptures strongs) |
| MorphGNT SBLGNT Edition (`morphgnt/sblgnt`) | `aaed91e57c8e4a8dc9a2383e129ca5e75fe6393d` | Morphology/lemmatization CC BY-SA 3.0, https://creativecommons.org/licenses/by-sa/3.0/; SBLGNT text CC BY 4.0 at the official SBLGNT license endpoint, https://creativecommons.org/licenses/by/4.0/ (pinned README points to http://sblgnt.com/license/) | Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition, Version 6.12, DOI 10.5281/zenodo.376200; SBLGNT copyright 2010 Society of Biblical Literature and Logos Bible Software |
| MACULA Greek Linguistic Datasets (`Clear-Bible/macula-greek`, SBLGNT lowfat) | `8423afe47b9e8f24b7772e808af45c7159a6fe7e` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ (component notices: Berean public domain, MARBLE permission, Cherith CC BY 4.0, N1904/SBLGNT component references) | MACULA Greek Linguistic Datasets, available at https://github.com/Clear-Bible/macula-greek/ |
| Open Scriptures BDB / LexicalIndex (`HebrewLexicon`, `BrownDriverBriggs.xml` + `LexicalIndex.xml`) | `21c9add13bc727d3a951361778e97e3ff7afd1ce` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/; underlying BDB (1906) and Strong's Hebrew dictionary text public domain | Open Scriptures Hebrew Bible Project (BDB and LexicalIndex) |
| STEPBible TBESG (`STEPBible/STEPBible-Data`) | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/; file header permits inclusion and reformatting with changes noted; based on Abbott-Smith | Tyndale House Cambridge and STEPBible.org (TBESG, based on Abbott-Smith) |
| STEPBible TEHMC/TEGMC (`STEPBible/STEPBible-Data`) | `5de0a47f35f0fc13dfe1430d104e5db8a4285f9c` | CC BY 4.0, https://creativecommons.org/licenses/by/4.0/; file header permits inclusion and reformatting with changes noted | Tyndale House Cambridge and STEPBible.org (TEHMC/TEGMC morphology code expansions) |
| KJV reference inventory (`bhf_agent/data/kjv_bible.json`) | Repository data file | King James Version public domain; used to enumerate English references for explicit no-equivalent rows | KJV reference inventory public domain |

No SBLGNT text is imported from MACULA. The imported SBLGNT surface text,
morphology, and lemmatization come from the separately attributed MorphGNT
source above. MACULA contributes the `strong` and `lemma` mapping fields and
surface-form compatibility evidence for each token reference/position; no
MACULA glosses, senses, semantic domains, or SBLGNT text are imported or
redistributed.

## LX5 expanded lexical depth and exclusions

LX5 adds expanded dictionary entries, numbered senses, source-cited sense
references, source word-group root/related-lemma relations, and morphology
code expansions from the pinned BDB/LexicalIndex and STEPBible TBESG/TEHMC/
TEGMC sources above. Each row retains source, license, attribution, revision,
and locator metadata. Source-specific definitions and sense distinctions are
preserved separately by source; they are not flattened into a single
definition. Deterministic identifiers and source citations are stored in
`lexical_expanded_entries`, `lexical_senses`, `lexical_sense_citations`,
`lexical_relations`, and `lexical_morphology_explanations`.

The following are explicitly excluded and not present in the database:

- STEPBible TBESH definitions, because the file header requires permission
  from Online Bible for definitions;
- MACULA Greek MARBLE `@ln`/`@domain` and semantic-domain fields, and MACULA
  Hebrew/SDBH semantic domains/senses, because these component fields are
  permission restricted and not cleared;
- standalone Abbott-Smith/Perseus LSJ/Middle Liddell editions, because no
  separately cleared and pinned edition is bundled;
- proprietary dictionaries (BDAG, HALOT, TWOT, NIDNTT).

Consequently `lexical_semantic_domains` has 0 rows. The API, UI, manifest, and
reports state that no license-cleared semantic-domain dataset is imported and
do not infer semantic domains from glosses, translations, or heuristics. The
Excluded and accepted decisions with reasons are recorded in
`lexical_source_decisions`.

## LX4 source-rendering sidecar

`renderings.json.gz` is generated by
`framework/lexical/tools/build_rendering_index.py` from the same pinned source
revisions already listed above: `HebrewStrong.xml` revision
`21c9add13bc727d3a951361778e97e3ff7afd1ce` (`<usage>` lists) and
`strongsgreek.xml` revision `0acd2f251c2d35ff8db2dece4e0593979d3ac223`
(`<kjv_def>` lists, public domain per the XML prologue). It stores only the
source-provided Strong's usage/KJV renderings that the LX2 entry table did not
retain. It is lexical evidence, not a per-translation token alignment, and it
contains no translation text, selected English words, or AI-generated
mappings. `renderings.manifest.json` records the archive SHA-256, entry counts,
source revisions, file digests, licenses, and attribution. Any redistributor
must keep the manifest and this notice with the sidecar.

## Statement of changes

The adapted dataset:

* converts the pinned XML/TSV sources into SQLite tables;
* normalizes script, lemma, form, and transliteration search columns;
* derives the `word_forms` table from verified verse tokens;
* adds verified verse mappings, preserving partial segment markers and
  explicitly labeling split, merged, partial, and no-equivalent relationships;
* adds Greek lemma compatibility classifications and explicit `source_gap`
  rows for incompatible or unclassified MACULA Strong's assignments;
* records same-reference edition gaps explicitly (for example Nehemiah 7:68,
  whose token is verified as KJV/ASV Nehemiah 7:69) instead of partial or
  ambiguous equivalences;
* restores original source token lemmas in `source_lemma` (and Greek `lemma`)
  separately from resolved dictionary entry lemmas in `dictionary_lemma`;
* records explicit edition coverage differences such as John 7:53–8:11 and
  absent/equivalent verses without manufacturing missing source tokens;
* adds LX5 expanded entries, numbered source senses, source-cited contextual
  sense references, source-recorded root/related-lemma groups, and
  deterministic morphology code expansions, while preserving source-specific
  distinctions and per-field provenance;
* records explicit source decisions for accepted and excluded resources;
* removes redundant indexes and keeps provenance, source locks, and schema
  metadata aligned.

Source tokens are not altered to manufacture missing verses. Where an English
reference has no verified equivalent source token, the runtime returns an
explicit unavailable or ambiguous result rather than a false equivalence.

## Redistribution requirements

Redistributors of the database or archive must:

1. retain the CC BY-SA 4.0 license notice and link;
2. retain the upstream attributions and source notices above;
3. indicate changes made to the adapted dataset;
4. share adapted material under CC BY-SA 4.0 (or a compatible later
   ShareAlike license where permitted);
5. not imply endorsement by the upstream projects or copyright holders.
