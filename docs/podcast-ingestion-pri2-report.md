# PLAISIO Podcast Research Ingestion Framework PRI2 report

Status: PRI2 implementation delivered for review on the existing draft PR #143
against `preview`. The PR remains draft. No transcript acquisition, no real
podcast research ingestion, no worker orchestration, no PRI3 work, no public
artifact change, no production behavior change, no CKL change, no CI gate
change, and no merge or promotion to `master` occurred.

## Worktree and isolation

- Base branch: `feature/podcast-research-ingestion` in the existing worktree
  `../plaisio-podcast-ingestion`.
- Draft PR: #143. No new branch or PR was created.
- Isolated state and runtime environment used for checks:
  - `BHF_DATA_DIR=$PWD/.bhf-data/pri2`
  - `BHF_STUDY_DB_PATH=$PWD/.bhf-data/pri2/study.sqlite`
  - `BHF_CKL_DATABASE_PATH=$PWD/.bhf-data/pri2/ckl.sqlite`
  - `BHF_PODCAST_STATE_DIR=$PWD/.bhf-data/podcast-research/pri2`
  - `TMPDIR=$PWD/.bhf-data/pri2/tmp`
- Generated check output stays under ignored `.bhf-data/`. No generated
  database, state file, transcript, or private research output was committed.

## Implementation

### Universal source registry

Added `framework/research/podcasts/sources.json` with registry schema version
`1.0`, `registry_revision: 1`, and one reviewed compatibility source:
`naked-bible-podcast` (`collection_id: naked-bible-podcast`).

The tracked entry declares:

- podcast metadata, one series (`naked-bible-podcast:main-series`), and the
  legacy host identity;
- `episode_id_policy` preserving `nbp-<12 hex>` IDs;
- `official_hosts` for the existing official site and media redirect hosts;
- `episode_catalogue_path: framework/research/naked_bible/archive.json`;
- transcript policy with locator types `page` and `timestamp`, quotation limit
  zero words, and permission required;
- independent rights decisions all `unknown` with
  `rights_reuse_status: transcript_reuse_not_verified` context;
- attribution, provenance, publication policy preserving existing disclosure
  and beta channel labels, adapter `naked-bible-compatibility` version `1.0`,
  and current registry fingerprints.

No new real source was added. Rights status for new sources remains out of
scope.

### Versioned JSON schemas

Added under `framework/research/podcasts/schema/`, all schema version `1.0`:

- `source-registry.schema.json`
- `source.schema.json`
- `episode.schema.json`
- `proposal.schema.json`
- `observation.schema.json`
- `locator.schema.json`
- `rights-decision.schema.json`
- `public-artifact.schema.json`

Existing Naked Bible archive schema `2.0` and public artifact schema `1.0` were
not changed. Schema versions are declared in
`framework/research/podcasts/schema_versions.py`.

### Deterministic validators and structured errors

Added `framework/research/podcasts/validators.py` and
`framework/research/podcasts/errors.py` with deterministic
`{code, path, message, details?}` errors. Validators cover:

- registry and source records, including duplicate `source_id` and
  `collection_id`, official-host URL checks, real ISO dates, positive
  durations, series references, rights enums, `granted`/`denied`/
  `not_applicable` evidence and date requirements, and stale packet/catalogue
  fingerprints;
- episode records, identity policy, transcript policy, status enums, and
  canonical episode fingerprints for new sources;
- page, timestamp, chunk, and paragraph locators, including bounds, ordering,
  known page count, official source URL, transcript hash, excerpt permission,
  and quotation word limit;
- observations: unknown source/episode, episode/source mismatch, speaker
  attribution, locator requirement, normalized Scripture references,
  primary/related array consistency, explicit/inferred type/basis rules,
  shared research subject IDs, evidence classifications, verified-evidence
  sources, AI disclosure, reviewer/date for reviewed records, eligibility
  requiring review, public channel rights and source policy, unanchored draft
  rules, and 12-word verbatim overlap scanning;
- proposal envelopes: session metadata, queue assignment/scope, prompt hash,
  canonical proposal hash, empty-observation reason, duplicate observation IDs,
  observation scope, and atomic JSON validity;
- public artifacts: schema fields, source rights and allowed channels,
  normalized/consistent Scripture references, locators, forbidden transcript
  or private fields, dataset metadata, AI disclosure, and provenance hashes.

Reuse:

- Scripture parsing, alias lookup, normalization, and comparison reuse
  `framework/canonical_library/scripture.py` unchanged.
- Research subject classification reuses
  `bhf_web/services/research_subjects.py` (`SUBJECT_LABELS` and
  `naked_bible_subjects`). No duplicate subject table or Scripture parser was
  added.

### Canonical fingerprints and fingerprint resolution

Added `framework/research/podcasts/fingerprints.py`.

- Canonical JSON uses UTF-8, sorted keys, compact separators, and no ASCII
  escaping.
- A self-referencing hash field is excluded from its own hash input:
  - `podcast_metadata_sha256` hashes the `podcast` object;
  - `episode_catalogue_sha256` hashes stored catalogue records with each
    record's `source_record_sha256` excluded, sorted by stable ID;
  - episode `source_record_sha256` hashes the episode excluding its own
    `source_record_sha256` (legacy Naked Bible stored hashes are preserved);
  - `proposal_sha256` hashes the proposal envelope excluding the top-level
    `proposal_sha256` and each observation's `provenance.proposal_sha256`, so
    the hash is not circular;
  - `prompt_sha256` and `transcript_sha256` are raw file-byte SHA-256 hashes;
  - `input_fingerprint` hashes registry revision, episode ID, episode source
    hash, transcript hash, prompt hash, and schema version.

The synthetic proposal fixture was updated to include `Isaiah 6` in
`related_scripture_references`, matching its `scripture_relationships` entry.
The public artifact example was also made consistent for every relationship.

### Structural validation versus source grounding

The implementation and docs distinguish structural validation from actual
source grounding:

- Valid JSON and matching speaker identifiers do not independently prove an
  observation is accurate.
- `source_grounding_status` is an independent automated field. Structural
  validation never upgrades it to `confirmed`.
- `review_status: reviewed` requires reviewer identity and date; no automatic
  process sets review or eligibility.
- `transcript_confirmed` speaker attribution requires a separately supplied
  transcript-confirmed identity; valid JSON alone produces
  `OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED`.
- Locator, speaker, relationship, and term grounding remains Stage 9 (PRI5).
- Public text is scanned for 12-word transcript overlap when transcript words
  are supplied.

### Stable episode identifiers and controlled reconciliation

Added `framework/research/podcasts/identifiers.py`.

- New episodes record source-provided feed GUIDs in `source_guid`.
- `derive_episode_id()` uses `source_guid` first, then canonical episode URL,
  and uses a title only for URL-less and GUID-less legacy records.
- `reconcile_episode_identity()` resolves by explicit existing ID, manual
  identity map, `source_guid`, then URL or stored `identity_aliases`.
- Matched episodes keep their `episode_id` when metadata, title, or official
  URLs change. Previous URLs and GUIDs are retained in `identity_aliases`.
- Existing Naked Bible `nbp-...` episode IDs and observation IDs are never
  renumbered or reused.

### Read-only Naked Bible compatibility adapter

Added `framework/research/podcasts/naked_bible_adapter.py`.

- Reads `framework/research/naked_bible/archive.json` read-only.
- Maps source metadata, 479 episodes, and 610 observations into the universal
  model without writing the archive.
- Preserves legacy IDs, speaker display strings, locators (existing page text
  parsed into page locators), Scripture relationships, grounding history,
  review state, publication status, dispositions, disclosures, and labels.
- Legacy-only fields are retained in `legacy_fields`.
- `map_universal_to_archive()` reverses the mapping losslessly.
- Does not promote review, eligibility, rights, or grounding status.

### Synthetic fixtures

Added under `tests/fixtures/podcast_research/`:

- `sources.json`: registry with three synthetic sources:
  - `example-podcast` (inline episodes, unknown rights, draft-only);
  - `example-teaching` (inline episodes, synthetic granted publication rights
    for public-artifact tests, `community_beta` allowed);
  - `example-interviews` (external episode catalogue path, unknown rights,
    draft-only).
- `catalogues/example-interviews-episodes.json`: external catalogue for the
  third source.
- `proposal.json` and `prompt.txt`: valid synthetic proposal with corrected
  Scripture array consistency and canonical hashes.
- `locators.json`: valid page, timestamp, chunk, and paragraph locators.
- `public_artifact.json`: synthetic public projection for `example-teaching`.
- `naked_bible_artifact_hashes.json`: baseline/current byte hashes for the
  Naked Bible archive, public projection, beta artifacts, and public audit.

All names, URLs under `.invalid`, identifiers, hashes, dates, timestamps, and
speakers are synthetic placeholders.

### CLI and documentation

- Added `tools/podcast_research.py`, a read-only CLI with `source validate`,
  `source list`, `source show`, `validate-proposal`, `validate-observation`,
  `naked-bible round-trip`, `fixtures validate`, and `schema list`.
- Added `docs/podcast-ingestion-registry-and-validation.md` for registry
  authoring, schema versions, stable identifiers, canonical fingerprints,
  structural validation versus grounding, validation commands, and structured
  error codes.
- Updated `docs/podcast-ingestion-data-contract.md`: PRI2 resolutions,
  consistency examples, approved paths, identity reconciliation, fingerprint
  rules, structural validation limits, episode fields, compatibility note, and
  storage paths.
- Updated `docs/podcast-ingestion-roadmap.md`: corrected PRI1 wording that
  described merging a draft PR; draft PRs stay draft until owners approve
  merge; added PRI2 implementation status for review.
- Updated `docs/podcast-ingestion-architecture.md`: recorded PRI2 path and CLI
  decisions.
- Updated `docs/README.md` index with the registry/validation doc and PRI2
  report.

## Compatibility evidence

### Baseline and resulting public artifact hashes

Recorded before implementation and rechecked after implementation. All values
are unchanged (byte-identical).

| Artifact | Baseline SHA-256 | Resulting SHA-256 | Result |
|---|---|---|---|
| `bhf_web/data/naked_bible_public.json` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | Byte-identical |
| `bhf_web/data/naked_bible_public_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `bhf_web/data/naked_bible_community_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `framework/research/naked_bible/archive.json` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | Unchanged input |
| `docs/narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-audit.json` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | Unchanged input |

### Round-trip and command equivalence

- `map_archive_to_universal(archive)` then `map_universal_to_archive()` equals
  the original archive object exactly: 479 episodes, 610 observations, all 16
  top-level keys, and every existing field value.
- `naked_bible_research.public_projection(round_tripped_archive)` serialized
  with the existing save format is byte-identical to
  `bhf_web/data/naked_bible_public.json`.
- Existing Naked Bible commands produced identical stdout hashes and exit
  codes before and after:
  - `naked_bible_research.py validate`: exit `0`, stdout SHA-256
    `c8cbecec28ff6e045a0f020db33b9aae6d237e5e028a6671f4b83d42f15fdd6c`
    both times.
  - `naked_bible_research.py report`: exit `0`, stdout SHA-256
    `a079218a7995d6d306d0a4ca8bd6660b5a34566c928ddcde32b504ac50668ffd`
    both times.
  - `naked_bible_research.py export-public --output <ignored path>`: exit `0`,
    output SHA-256 `8047e893...` both times, matching committed
    `naked_bible_public.json`.
  - `scripts/validate_naked_bible_artifacts.py`: exit `0`, stdout SHA-256
    `de5cf508030fc07dc4aa60057196a06941c3d6034974f374c500620ca7f0253e`
    both times.
- Existing Naked Bible public beta artifact validation passes, and the
  community beta file remains byte-identical to the public beta file.
- Existing editorial preview, public projection, reconciliation,
  consolidation, verification, batch runner, unified research, research
  trails, research category coverage, Narrative Explorer API, and CKP4/CKP5
  regression tests pass unchanged.
- No production runtime module under `bhf_web/` or `bhf_agent/` imports the new
  ingestion modules.
- `vercel.json` `includeFiles` and `MANIFEST.in` are unchanged. No new public
  artifact path was added to either file.
- No CKL JSON, CKL SQLite input, NE-9C, or NE-10 record changed.

## Verification commands and results

Run from the isolated worktree with the isolated state environment above.

| Check | Result |
|---|---|
| `python tools/validate.py framework/` | Passed: `OK — 94 module(s) valid.` |
| `python -m pytest -q tests/test_podcast_research_pri2.py` | Passed: `45 passed`. |
| Targeted regression set (new PRI2 tests plus Naked Bible research, public beta, editorial preview, public projection, reconciliation, consolidation, verification, batch runner, unified research, unified research route, research trails, research category coverage, Narrative Explorer API, CKP4, CKP5) | Passed: `211 passed, 1 skipped, 1 warning in 26.36s`. |
| `python tools/naked_bible_research.py validate` | Exit `0`, output unchanged from baseline. |
| `python tools/naked_bible_research.py report` | Exit `0`, output unchanged from baseline. |
| `python tools/naked_bible_research.py export-public --output .bhf-data/pri2/after-export-public.json` | Exit `0`, byte-identical to committed public projection. |
| `python scripts/validate_naked_bible_artifacts.py` | Exit `0`, output unchanged from baseline. |
| `python tools/naked_bible_public_beta.py verify` | Exit `1`, existing documented skip condition: deterministic rebuild requires private local `plaisio-source-cache/text`, which is not committed. Committed artifacts validate separately. No files changed. |
| `python scripts/check_research_integrity.py --artifacts .bhf-data/pri2/research-integrity --database .bhf-data/pri2/ckl-integrity.sqlite` | Exit `0`: 7 tests, 0 failures, 1 skipped (`naked-bible-beta-verify`, same documented skip reason). CKL JSON validation, CKL SQLite build/verify, Naked Bible archive validate/report, and beta artifact validation passed. |
| `python tools/podcast_research.py source validate` | Exit `0`, `valid: true`, 1 source, 479 episodes. |
| `python tools/podcast_research.py fixtures validate` | Exit `0`, registry (3 sources), proposal, public artifact, and 4 locator types valid. |
| `python tools/podcast_research.py naked-bible round-trip` | Exit `0`, `round_trip_equal: true`, 479 episodes, 610 observations. |
| `git diff --check` | Exit `0`. |

Not run: full Playwright/Selenium/WebKit browser suites, full Docker build,
production release gate, hosted Vercel bundle measurement. No runtime behavior,
public artifact, or deployment input changed; `python tools/validate.py
framework/` and the targeted research/CKP regression set passed.

## Implementation acceptance checklist

1. [x] Registry validator accepts valid synthetic entries for three sources and
   rejects duplicate `source_id`, non-official host URL, invalid date,
   non-positive duration, missing series reference, invalid rights enum,
   `granted` without evidence/date, and stale fingerprint. Explicit tests:
   `tests/test_podcast_research_pri2.py` registry tests.
2. [x] Observation validator rejects unknown episode, unknown source,
   unnormalized Scripture reference, reference in both primary/related arrays,
   explicit relationship with inferred-only type, inferred relationship labeled
   explicit, missing locator, timestamp beyond duration, invalid page number,
   fabricated speaker, unverified evidence presented as verified, AI-assisted
   without disclosure, reviewed without reviewer, eligible without review, and
   public record with unknown publication rights. Explicit tests in
   `tests/test_podcast_research_pri2.py`.
3. [x] Validator accepts synthetic `page`, `timestamp`, `chunk`, and
   `paragraph` locators and rejects malformed forms.
4. [x] Naked Bible compatibility round-trip preserves every existing archive
   field value and current `naked_bible_public.json`,
   `naked_bible_public_beta.json`, and `naked_bible_community_beta.json` files
   are byte-identical. Test-only projection check and artifact-hash fixture
   added.
5. [x] Existing Naked Bible `validate`, `report`, and `export-public` outputs
   and exit codes match baseline; artifact validation matches baseline.
6. [x] No production runtime import of new ingestion modules; no change to
   `vercel.json`, `includeFiles`, `MANIFEST.in`, or deployed artifact bytes.
   Regression test checks the runtime import boundary and deployment inputs.
7. [x] `python tools/validate.py framework/` passes. Targeted tests pass
   (211 passed, 1 skipped). `git diff --check` passes.
8. [x] Existing CKL and Naked Bible integrity commands run unchanged; the
   skipped deterministic transcript rebuild is reported with its existing skip
   reason.

## Data contract review resolutions

- Scripture relationship arrays and reference lists are required to match
  exactly; the synthetic observation and public artifact examples were fixed,
  and the validator rejects mismatches.
- Canonical fingerprint calculation is defined; self-referencing hash fields
  are excluded from their own inputs (including observation
  `provenance.proposal_sha256` inside proposal hashing).
- Structural validation is documented and tested as separate from actual
  source-grounding verification. Valid JSON and matching speaker identifiers
  do not prove accuracy, and the validator never grants review or grounding.
- Stable episode identifiers are preserved when metadata or official URLs
  change using source-provided GUIDs, identity aliases, and controlled manual
  identity reconciliation. Existing Naked Bible IDs remain unchanged.
- PRI1 roadmap wording that described merging a draft PR was corrected; the
  existing PR stays draft throughout implementation.

## Limitations

- PRI2 validates structure and contract consistency only. It does not fetch or
  verify metadata, acquire transcripts, normalize transcripts, call AI services,
  verify source grounding, or generate public artifacts.
- Legacy Naked Bible records do not contain transcript checksums or proposal
  hashes; compatibility mapping records `null` for those values instead of
  fabricating hashes. Legacy page locators are parsed from existing
  machine-readable `source_locator` text.
- The synthetic public artifact fixture demonstrates schema validation only and
  does not authorize a beta channel or claim real rights permission.
- The existing Naked Bible deterministic public-beta rebuild still requires
  the private local `plaisio-source-cache/text` transcript cache. Its existing
  skip condition is reported; committed beta artifacts pass their validator.
- The tracked registry contains only the Naked Bible compatibility source.
  Onboarding real new sources and their rights decisions belongs to later
  phases.

## Explicit non-actions

- No new podcast transcripts or audio were acquired.
- No real podcast research was ingested; no archive or public data changed.
- No worker orchestration or queue implementation was added.
- No PRI3 discovery, acquisition, or normalization work was started.
- No CKL JSON, NE-9C, or NE-10 record changed.
- No production behavior, route, service, deployment configuration, or CI gate
  changed.
- No new branch or pull request was created.
- No merge or promotion to `master` occurred; draft PR #143 remains draft.
