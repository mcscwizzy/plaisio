# PLAISIO podcast ingestion registry and validation

Status: PRI2, PRI3, PRI4, and PRI5 implementation documentation. This document
explains registry authoring, schema versions, stable identifiers, canonical
fingerprints, structural validation versus source grounding, PRI3 stage
commands and local state, PRI4 queue, worker, template, and proposal-inbox
commands, PRI5 validation/coverage/duplicate commands, validation commands, and
structured validator error codes. No transcripts or real podcast research are
included.

## Files and ownership

| Path | Purpose | Tracked? | Deployed? |
|---|---|---:|---:|
| `framework/research/podcasts/sources.json` | Universal source registry. PRI2 contains the Naked Bible compatibility source only. | Yes | No |
| `framework/research/podcasts/schema/*.schema.json` | Versioned JSON schemas. | Yes | No |
| `framework/research/podcasts/validators.py` | Deterministic structural validators. | Yes | No |
| `framework/research/podcasts/naked_bible_adapter.py` | Read-only Naked Bible archive compatibility adapter. | Yes | No |
| `framework/research/podcasts/fingerprints.py` | Canonical JSON fingerprint helpers. | Yes | No |
| `framework/research/podcasts/identifiers.py` | Identifier rules and episode identity reconciliation. | Yes | No |
| `framework/research/podcasts/errors.py` | Stable structured error codes. | Yes | No |
| `framework/research/podcasts/schema_versions.py` | Declared schema versions. | Yes | No |
| `tools/podcast_research.py` | Read-only validation CLI. | Yes | No |
| `tests/fixtures/podcast_research/` | Synthetic fixtures for three sources, proposal, locators, public artifact, and artifact hashes. | Yes | No |
| Local queue, prompts, proposals, transcripts, cache | Ignored local state only. | No | No |

PRI2 adds no production runtime import, no new public artifact, no change to
`vercel.json`, `includeFiles`, `MANIFEST.in`, CKL data, or Naked Bible data.

## Schema versions

Every universal contract object carries `schema_version`. The current
universal version is `"1.0"`.

| Schema file | Version | Meaning |
|---|---:|---|
| `source-registry.schema.json` | 1.0 | Registry document with `sources` array. |
| `source.schema.json` | 1.0 | One podcast source record. |
| `episode.schema.json` | 1.0 | One episode record with stable identity and discovery policy. |
| `proposal.schema.json` | 1.0 | Private worker proposal envelope. |
| `observation.schema.json` | 1.0 | Durable research observation. |
| `locator.schema.json` | 1.0 | Page, timestamp, chunk, or paragraph locator. |
| `rights-decision.schema.json` | 1.0 | One rights decision; four per source. |
| `public-artifact.schema.json` | 1.0 | Deterministic public projection. |

Version rules:

- **MAJOR**: incompatible field or meaning changes.
- **MINOR**: additive optional fields.
- **PATCH**: validation or documentation corrections without data changes.

Existing Naked Bible archive schema `"2.0"` and public artifact schema `"1.0"`
are unchanged. Legacy Naked Bible files keep their current paths and
validators.

## Registry authoring

The registry document is:

```json
{
  "schema_version": "1.0",
  "registry_revision": 1,
  "sources": [{"schema_version": "1.0"}]
}
```

Each source record requires:

- `source_id` (lowercase slug), `collection_id`, and `revision`;
- `podcast` metadata: `name`, `publisher` (string or null), `hosts`, optional
  `guests`, `official_website` (HTTPS), `rss_feed_url` (HTTPS or null), optional
  `language`, and at least one `series` object with `series_id` and `title`;
- `official_hosts`: hostname allowlist for episode, media, transcript, and
  verification URLs;
- either inline `episodes` or an existing repository-relative
  `episode_catalogue_path`. Small synthetic fixtures may use inline episodes;
  larger catalogues use a catalogue file;
- `episode_id_policy`: optional, with `prefix` and/or `pattern` and identity
  fallback declarations;
- `transcript`: availability policy, allowed `locator_types`, acquisition
  method, `max_quotation_words`, and permission flag;
- `attribution`: display name, required text, and source-link rule;
- `rights`: four independent decisions (`acquisition`, `processing`,
  `quotation`, `publication`) with status, scope, evidence reference, decision
  date, reviewer, and notes;
- `provenance`, `adapter` (`id`, `version`), `publication` (allowed channels,
  disclosure, optional artifact path), and `fingerprints`;
- `fingerprints.podcast_metadata_sha256` and
  `fingerprints.episode_catalogue_sha256` matching the current content.

Authorship guidance:

1. Do not add a real new source until its metadata is verified and rights
   status is recorded separately. PRI2 keeps new-source rights out of scope.
2. Keep unknown values explicit: `null`, empty optional arrays where allowed,
   or rights status `unknown`. Never infer a guest, speaker, date, transcript
   link, or permission.
3. Use HTTPS URLs on declared official hosts. Include a legacy media redirect
   host only when the existing source truly uses it, as the Naked Bible
   compatibility entry does for `dts.podtrac.com`.
4. Increment `revision` when tracked source configuration changes. Recompute
   both fingerprints and `last_reviewed_at`.
5. Keep synthetic test sources in `tests/fixtures/podcast_research/sources.json`;
   keep the tracked registry limited to reviewed compatibility sources.
6. The generic RSS/HTML adapter reads standard `itunes:season` and
   `itunes:episode` values. Two items with distinct non-empty GUIDs remain
   separate candidates even when they share a generic `<link>` URL. It does
   not require transcript files to be present for metadata-only onboarding.

Recompute registry fingerprints with the helpers or by updating the fixture
generator used for tests. The tracked registry currently validates with zero
errors.

## Stable identifiers

| Object | Format | Rule |
|---|---|---|
| `source_id` | `[a-z0-9]+(-[a-z0-9]+)*` | Stable for source lifetime. Naked Bible uses `naked-bible-podcast`. |
| `series_id` | `<source_id>:<slug>` | Stable within a source. |
| `episode_id` | Existing `nbp-<12 hex>` for Naked Bible; new sources use `<source_id>:ep-<12 hex>` or a registry-declared prefix | Never reuse or renumber. |
| `person_id` | `<source_id>:person:<slug>` | Stable person identity within a source. |
| `observation_id` | `<source_id>:obs:<slug>`; legacy Naked Bible IDs preserved | Stable after first creation. |
| `proposal_id` | `<source_id>:prop:<job_id>:<episode_id>:<hash8>` | Private queue proposal only. |
| `locator_id` | `<episode_id>:loc:<index>` | Stable locator key. |

### Episode identity preservation

New episodes record the source-provided feed GUID in `source_guid`.
`derive_episode_id()` uses:

1. `source_guid` (primary);
2. canonical episode URL (fallback);
3. title only when both GUID and URL are unavailable.

`reconcile_episode_identity()` resolves observed metadata in this order:

1. explicit existing `episode_id`;
2. manual identity map (observed URL or GUID to existing ID);
3. `source_guid`;
4. current URL or stored `identity_aliases`.

A matched episode keeps its `episode_id` when title, metadata, or official URL
changes. Previous URLs and GUIDs are appended to `identity_aliases`.
Reconciliation never renumbers an existing episode automatically. Existing
Naked Bible `nbp-...` IDs and observation IDs are preserved exactly.

## Canonical fingerprints

Canonical JSON is UTF-8 with sorted keys, compact separators, and no ASCII
escaping. Self-referencing hash fields are excluded from their own inputs:

- `podcast_metadata_sha256`: canonical hash of the `podcast` object.
- `episode_catalogue_sha256`: canonical hash of stored catalogue records with
  each record's `source_record_sha256` excluded, sorted by stable ID.
- Episode `source_record_sha256`: canonical hash of the episode record
  excluding its own `source_record_sha256`. Legacy Naked Bible episode hashes
  keep their stored values for compatibility.
- `proposal_sha256`: canonical hash of the proposal envelope excluding the
  top-level `proposal_sha256` and each observation's
  `provenance.proposal_sha256` (otherwise the hash would reference itself).
- `prompt_sha256` and `transcript_sha256`: raw file-byte SHA-256 hashes.
- `input_fingerprint`: canonical hash of registry revision, episode ID,
  episode source hash, transcript hash, prompt hash, and schema version.

## Structural validation versus source grounding

`validate_registry`, `validate_source`, `validate_episode`,
`validate_locator`, `validate_observation`, `validate_proposal`, and
`validate_public_artifact` are **structural validators**. They check fields,
identifiers, enums, cross-field rules, locators, rights decisions, review
gates, and proposal scope.

Structural validity does not prove that an observation is accurate. Valid JSON
and a matching `registry_match` speaker do not independently verify accuracy or
transcript grounding. In particular:

- `source_grounding_status` is an independent automated status. The validator
  never upgrades it to `confirmed`.
- `review_status: reviewed` requires a reviewer and date, and the validator
  never creates that state.
- `publication_eligibility: eligible` requires prior review.
- `attribution_status: transcript_confirmed` requires a separately supplied
  transcript-confirmed speaker identity; valid JSON alone is rejected.
- Locator, speaker, relationship, and term grounding is Stage 9 (PRI5).
- Public text is scanned for 12-word verbatim transcript overlap when
  transcript words are supplied.

Naked Bible mapped observations keep their existing draft/withheld/review
state. Structural validation never promotes them.

## Naked Bible compatibility adapter

`framework/research/podcasts/naked_bible_adapter.py` reads
`framework/research/naked_bible/archive.json` read-only and maps it into the
universal model:

- source record, 479 episodes, 610 observations;
- legacy IDs, speaker display strings, locators (page ranges), Scripture
  relationships, grounding history, review state, and status fields preserved;
- legacy-only fields retained in `legacy_fields`;
- `map_universal_to_archive()` reverses the mapping losslessly.

The round trip preserves every existing archive field value. The committed
`naked_bible_public.json`, `naked_bible_public_beta.json`, and
`naked_bible_community_beta.json` files remain byte-identical and pass their
existing validators. No archive or public file is written by the adapter.

## Validation commands

Run from the repository root with the project virtual environment:

```sh
# Validate the tracked registry (Naked Bible compatibility source)
python tools/podcast_research.py source validate

# Inspect registry sources
python tools/podcast_research.py source list --json
python tools/podcast_research.py source show --source naked-bible-podcast

# Validate synthetic fixtures: 3-source registry, proposal, public artifact, locators
python tools/podcast_research.py fixtures validate

# Validate a proposal with its prompt file and optional queue assignment JSON
python tools/podcast_research.py validate-proposal \
  --proposal tests/fixtures/podcast_research/proposal.json \
  --prompt tests/fixtures/podcast_research/prompt.txt \
  --registry tests/fixtures/podcast_research/sources.json

# Validate one observation JSON file against a registry source/episode
python tools/podcast_research.py validate-observation \
  --observation path/to/observation.json \
  --registry framework/research/podcasts/sources.json

# Prove lossless Naked Bible archive round trip
python tools/podcast_research.py naked-bible round-trip

# List schema files and versions
python tools/podcast_research.py schema list

# Existing Naked Bible regression and integrity commands
python tools/naked_bible_research.py validate
python tools/naked_bible_research.py report
python tools/naked_bible_research.py export-public --output /tmp/naked_bible_public.json
python scripts/validate_naked_bible_artifacts.py
python tools/validate.py framework/
git diff --check
```

All PRI2 CLI commands are read-only: no writes, no network requests, no
transcript acquisition, and no research ingestion.

## Validator error format

Each error is a deterministic object:

```json
{
  "code": "SCRIPTURE_ARRAY_MISMATCH",
  "path": "observation",
  "message": "primary_scripture_references and related_scripture_references must equal the relationship role sets.",
  "details": {
    "primary_expected": ["Exodus 3"],
    "primary_actual": ["Exodus 3"]
  }
}
```

`details` appears only when useful. Validators return errors in deterministic
order.

### Error codes

Generic:

- `SCHEMA_VERSION_UNSUPPORTED`
- `FIELD_MISSING`, `FIELD_TYPE_INVALID`, `FIELD_VALUE_INVALID`
- `ID_FORMAT_INVALID`, `ID_DUPLICATE`
- `URL_NOT_HTTPS`, `URL_HOST_NOT_ALLOWED`
- `DATE_INVALID`
- `FINGERPRINT_INVALID`, `FINGERPRINT_STALE`

Registry and source:

- `REGISTRY_SOURCE_DUPLICATE`, `REGISTRY_COLLECTION_DUPLICATE`
- `REGISTRY_EPISODE_CATALOGUE_MISSING`
- `REGISTRY_EPISODE_ID_PREFIX_INVALID`
- `REGISTRY_SERIES_UNKNOWN`, `REGISTRY_SERIES_ID_INVALID`,
  `REGISTRY_SERIES_DUPLICATE`
- `REGISTRY_PERSON_UNKNOWN`
- `REGISTRY_EPISODE_URL_DUPLICATE`
- `DURATION_NOT_POSITIVE`

Rights:

- `RIGHTS_STATUS_INVALID`
- `RIGHTS_SCOPE_REQUIRED`
- `RIGHTS_EVIDENCE_REQUIRED`
- `RIGHTS_DATE_REQUIRED`
- `RIGHTS_REASON_REQUIRED`

Locators:

- `LOCATOR_MISSING`
- `LOCATOR_TYPE_INVALID`
- `LOCATOR_TIMESTAMP_INVALID`
- `LOCATOR_TIME_OUT_OF_RANGE`
- `LOCATOR_END_BEFORE_START`
- `LOCATOR_PAGE_INVALID`, `LOCATOR_PAGE_OUT_OF_RANGE`
- `LOCATOR_CHUNK_INVALID`
- `LOCATOR_PARAGRAPH_INVALID`
- `LOCATOR_EXCERPT_NOT_ALLOWED`, `LOCATOR_QUOTATION_LIMIT_EXCEEDED`
- `LOCATOR_ID_UNKNOWN`

Scripture and relationships:

- `SCRIPTURE_REFERENCE_UNNORMALIZED`
- `SCRIPTURE_REFERENCE_DUPLICATE`
- `SCRIPTURE_ROLE_CONFLICT`
- `SCRIPTURE_ARRAY_MISMATCH`
- `SCRIPTURE_ANCHOR_REQUIRED`
- `RELATIONSHIP_TYPE_INVALID`
- `RELATIONSHIP_BASIS_MISMATCH`
- `RELATIONSHIP_ROLE_MISMATCH`
- `RELATIONSHIP_REFERENCE_DUPLICATE`
- `RELATIONSHIP_BASIS_NOTE_REQUIRED`

Observations:

- `OBSERVATION_SOURCE_UNKNOWN`
- `OBSERVATION_EPISODE_UNKNOWN`
- `OBSERVATION_EPISODE_SOURCE_MISMATCH`
- `OBSERVATION_SPEAKER_UNKNOWN`
- `OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED`
- `OBSERVATION_SPEAKER_UNCONFIRMED_NOT_ALLOWED`
- `OBSERVATION_SUBJECT_UNKNOWN`
- `OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID`
- `OBSERVATION_VERIFIED_EVIDENCE_INVALID`
- `OBSERVATION_VERIFIED_EVIDENCE_SOURCES_REQUIRED`
- `OBSERVATION_AI_DISCLOSURE_REQUIRED`,
  `OBSERVATION_AI_DISCLOSURE_INVALID`
- `OBSERVATION_REVIEWER_REQUIRED`
- `OBSERVATION_ELIGIBILITY_REQUIRES_REVIEW`
- `OBSERVATION_PUBLICATION_RIGHTS_REQUIRED`
- `OBSERVATION_PUBLICATION_POLICY_BLOCKED`
- `OBSERVATION_UNANCHORED_DRAFT_INVALID`
- `OBSERVATION_VERBATIM_OVERLAP`
- `OBSERVATION_EVIDENCE_BOUNDARY_REQUIRED`
- `OBSERVATION_ORIGINAL_LANGUAGE_INVALID`
- `OBSERVATION_COMPETING_INTERPRETATION_INVALID`
- `OBSERVATION_QUALIFICATION_INVALID`
- `OBSERVATION_DUPLICATE_ID`

Proposals:

- `PROPOSAL_SESSION_INVALID`
- `PROPOSAL_ASSIGNMENT_MISMATCH`
- `PROPOSAL_EPISODE_OUT_OF_SCOPE`
- `PROPOSAL_PROMPT_HASH_MISMATCH`
- `PROPOSAL_HASH_MISMATCH`
- `PROPOSAL_EMPTY_REQUIRES_REASON`
- `PROPOSAL_DUPLICATE_OBSERVATION_ID`
- `PROPOSAL_OBSERVATION_SCOPE_MISMATCH`
- `PROPOSAL_FILE_INVALID`

Public artifacts:

- `PUBLIC_FORBIDDEN_FIELD`
- `PUBLIC_RIGHTS_REQUIRED`
- `PUBLIC_CHANNEL_NOT_ALLOWED`
- `PUBLIC_DATASET_INVALID`

The authoritative constants are in
`framework/research/podcasts/errors.py`.

## PRI3 stage commands and local state

PRI3 adds independently executable stages 1-4 in
`framework/research/podcasts/pipeline.py`. The generic adapter is documented in
`adapters.py` and the Naked Bible adapter remains read-only.

Commands:

```sh
python tools/podcast_research.py discover --source <id> --limit 20 --dry-run
python tools/podcast_research.py verify-metadata --source <id> --limit 20
python tools/podcast_research.py acquire --source <id> --limit 5
python tools/podcast_research.py normalize --source <id> --limit 5
python tools/podcast_research.py status --source <id> --json
python tools/podcast_research.py cache status --source <id> --json
python tools/podcast_research.py retry --stage acquisition --source <id> --reset-pause
python tools/podcast_research.py recover --dry-run
```

All stage commands accept `--source`, `--registry`, `--base-dir`,
`--state-dir`, `--dry-run`, `--json`, `--limit`, `--offset`, `--batch-size`,
`--max-retries`, `--force`, `--reset-pause`, `--episode`, and `--checkpoint`.
PRI3 commands also accept `--transport-fixture` for test-only mocked responses.
Aliases exist for `discovery`, `verify`/`verification`, `acquisition`, and
`normalization`. Exit code `0` means success or dry-run, `2` means paused or
blocked by authorization, and `1` means an error.

`--dry-run` performs zero persistent writes and zero network requests. It plans
actions from the registry and existing local state only. Checkpoints are always
written on non-dry-run stage completion, so `--checkpoint` is accepted for
explicit operator intent.

### Isolated state root layout

Default state root: `.bhf-data/podcast-research`, overridden by
`BHF_PODCAST_STATE_DIR` or `--state-dir`. A state root inside the repository is
allowed only under ignored `.bhf-data` or `.bhf-benchmark-evidence`. Operator
private paths outside the repository are allowed. Tracked paths, symlinks,
absolute path parts, and `..` traversal are rejected.

| Local path | Contents |
|---|---|
| `checkpoints/<source_id>/<stage>/<episode-hash>/rNNNN.json` | Atomic per-episode checkpoint and attempt history. Stages: `discovery`, `verification`, `acquisition`, `normalization`. |
| `cache/<source_id>/blobs/<sha256>.bin` | Authorized raw source bytes from acquisition. |
| `cache/<source_id>/manifest.json` | Origin URL, final/requested URL, redirects, retrieval time, HTTP status, content type, byte size, checksum, relative cache path, and independent rights decision reference. |
| `normalized/<source_id>/<episode-hash>/<document-sha256>.json` | Deterministic normalized transcript document. |
| `run-state/<source_id>.json` | Machine-readable paused, blocked, or error state with resume requirement. |
| `quarantine/temps/...partial` | Leftover temporary files found during recovery; never accepted as checkpoints. |

A checkpoint records schema version, stage, source ID, stable episode ID,
source registry revision, checkpoint revision, input fingerprint, parser or
engine version, result hash for complete checkpoints, status, timestamps,
error/blocking details, attempts, stage details, and the stage output for
complete work. Same input fingerprint reuses one revision and one checkpoint
file; retry appends attempts. A changed input fingerprint creates the next
number, retains all previous checkpoint files, and leaves previous normalized
documents and cache blobs intact. Checkpoint writes use a same-directory
temporary file and atomic replacement.

Normalized documents carry `normalization_version`,
`normalized_text_sha256`, `transcript_sha256` (raw source bytes), a subset
`locator_types`, `page_count`, `paragraphs`, `chunks`, `segments`, `locators`,
and quality flags. Paragraph and chunk anchors always exist. Page anchors and
`page_count` exist only when form-feed page breaks are present. Timestamp
anchors exist only when timestamp markers are present in the authorized
source. Missing pages or timestamps stay absent and are never invented.
Excerpts are not added by normalization.

### Authorization and pause behavior

- Acquisition checks only `rights.acquisition.status == "granted"` before any
  network request. A missing decision makes zero requests and records the
  machine-readable `ACQUISITION_NOT_AUTHORIZED` blocked reason.
- Normalization checks `rights.processing` independently and also requires a
  current authorized acquisition checkpoint. Quotation and publication
  decisions do not authorize or block ingestion stages.
- Transient network/5xx failures retry up to `--max-retries` (default 2,
  total 3 attempts). Permanent HTTP failures, unsafe URLs, unsafe XML,
  unsupported content, oversized responses, and parse failures are not
  retried.
- HTTP 401/403, HTTP 429, rate-limit exhaustion headers, and provider
  usage-limit JSON bodies pause the source immediately with no retry. Further
  stage calls return the paused state and make zero requests. `retry` without
  `--reset-pause` keeps the pause; `--reset-pause` clears it after the operator
  addresses the cause.

### PRI3 error codes

Added in `errors.py` alongside the PRI2 codes:

- URL and security: `URL_INVALID`, `URL_NOT_HTTPS`, `URL_HOST_NOT_ALLOWED`,
  `URL_PRIVATE_NETWORK`, `URL_CREDENTIALS_NOT_ALLOWED`, `URL_PORT_NOT_ALLOWED`,
  `URL_PATH_UNSAFE`, `XML_UNSAFE`, `STATE_PATH_UNSAFE`, `PATH_UNSAFE`,
  `FIXTURE_PATH_UNSAFE`.
- Adapter and fetch: `ADAPTER_UNSUPPORTED`, `FETCHER_REQUIRED`,
  `FETCH_TRANSIENT_ERROR`, `FETCH_HTTP_ERROR`, `FETCH_AUTH_ERROR`,
  `FETCH_USAGE_LIMIT`, `FETCH_REDIRECT_BLOCKED`, `FETCH_RESPONSE_TOO_LARGE`,
  `FETCH_UNSUPPORTED_CONTENT`, `FETCH_PARSE_ERROR`,
  `FETCH_INVALID_TRANSPORT_RESPONSE`, `DISCOVERY_TITLE_MISSING`,
  `DISCOVERY_LINK_MISSING`, `EPISODE_VALIDATION_FAILED`.
- Authorization and cache: `ACQUISITION_NOT_AUTHORIZED`,
  `PROCESSING_NOT_AUTHORIZED`, `ACQUISITION_REQUIRED`,
  `NO_OFFICIAL_TRANSCRIPT_REFERENCE`, `CACHE_ENTRY_MISSING`,
  `CACHE_BLOB_MISSING`, `CACHE_INTEGRITY_ERROR`.
- Transcript: `TRANSCRIPT_EMPTY`, `TRANSCRIPT_MALFORMED`,
  `TRANSCRIPT_UNSUPPORTED`, `STAGE_INTERNAL_ERROR`.

## PRI4 queue, worker, template, and proposal-inbox commands

PRI4 adds reusable orchestration business logic in
`framework/research/podcasts/orchestration.py` (`PodcastQueueService`) shared by
CLI commands and the future local Research Console. The SQLite queue lives at
`<state-root>/queue.sqlite` (WAL mode, schema migrations, append-only event
triggers). The tracked base prompt template is
`framework/research/podcasts/prompt_templates/research_extraction_v1.txt`;
local template revisions live in the queue database.

Commands:

```sh
python tools/podcast_research.py queue init
python tools/podcast_research.py queue enqueue --source <id> --episode <episode-id>
python tools/podcast_research.py queue next-prompt --job <job-id>
python tools/podcast_research.py queue ingest --job <job-id>
python tools/podcast_research.py queue status --job <job-id> --json
python tools/podcast_research.py queue pause --job <job-id> --reason-code FETCH_USAGE_LIMIT
python tools/podcast_research.py queue resume --job <job-id>
python tools/podcast_research.py queue retry --job <job-id>
python tools/podcast_research.py queue cancel --job <job-id>
python tools/podcast_research.py queue recover --dry-run
python tools/podcast_research.py queue history --job <job-id> --episode <episode-id> --json
python tools/podcast_research.py queue template list
python tools/podcast_research.py queue template show --version 1
python tools/podcast_research.py queue template create --file <template-file>
python tools/podcast_research.py queue template activate --version 2 --confirm
python tools/podcast_research.py queue template rollback --to-version 1 --confirm
python tools/podcast_research.py queue template diff --from-version 1 --to-version 2
python tools/podcast_research.py queue template history --json
```

All queue commands accept `--state-dir`, `--dry-run`, and `--json` where
applicable. Exit code `0` means success or dry-run, `2` means blocked by
missing processing authorization or a paused job, and `1` means an error.
Template activation and rollback require explicit `--confirm`.

### PRI4 local state layout additions

| Local path | Contents |
|---|---|
| `queue.sqlite` | Isolated SQLite job queue, episodes, sessions, leases, checkpoints, proposals, templates, append-only events, and structured errors. |
| `prompts/<job-id>/<session-id>.txt` | Self-contained prompt for a worker session. |
| `prompts/<job-id>/<session-id>.assignment.json` | Exact prompt hash, per-episode input fingerprints, source metadata, and normalized-document locators. |
| `inbox/<job-id>/` | Atomic JSON proposal files submitted by workers. |
| `checkpoints/queue/<job-id>/<episode-hash>/rNNNN.json` | Accepted immutable proposal checkpoints. |
| `quarantine/proposals/<job-id>/` | Rejected, conflicting, malformed, or superseded proposal files. |
| `quarantine/temps/` | Leftover temporary worker or state files moved during recovery. |

Queue states include `pending`, `running`, `paused`, `retry_wait`,
`completed`, `failed`, `cancelled`, and `review_required`. Prompt generation
requires a granted processing right; missing authorization writes no prompt and
opens no session. The Freebuff adapter declares only documented interactive
capabilities, never invents headless/structured-output/timeout flags, never
simulates keyboard input, and never chains sessions automatically. The fake and
generic file-inbox adapters share the same assignment/inbox contract.

### PRI4 error code families

Added in `errors.py` alongside PRI2 and PRI3 codes:

- Queue and leases: `QUEUE_SCHEMA_UNSUPPORTED`,
  `QUEUE_SCHEMA_MIGRATION_FAILED`, `QUEUE_JOB_UNKNOWN`, `QUEUE_JOB_TERMINAL`,
  `QUEUE_JOB_PAUSED`, `QUEUE_JOB_NOT_ACTIVE`,
  `QUEUE_INVALID_STATE_TRANSITION`, `QUEUE_EPISODE_UNKNOWN`,
  `QUEUE_EPISODE_DUPLICATE`, `QUEUE_EPISODE_EMPTY`, `QUEUE_BATCH_INVALID`,
  `QUEUE_JOB_INPUT_INVALID`, `QUEUE_DRY_RUN_WRITE`, `QUEUE_LEASE_NOT_HELD`,
  `QUEUE_LEASE_ACTIVE`, `QUEUE_LEASE_EXPIRED`, `QUEUE_LEASE_RECOVERED`,
  `NORMALIZED_TRANSCRIPT_REQUIRED`.
- Workers, sessions, and limits: `WORKER_UNKNOWN_ADAPTER`,
  `WORKER_ADAPTER_MISMATCH`, `WORKER_ADAPTER_UNSUPPORTED`,
  `WORKER_SESSION_BUDGET_INVALID`, `WORKER_INTERNAL_CUTOFF_INVALID`,
  `WORKER_INTERRUPTED`, `WORKER_WORKSPACE_TRACKED_CHANGES`,
  `SESSION_AUTH_LIMIT`, `SESSION_USAGE_LIMIT`, `MAX_ATTEMPTS_EXCEEDED`.
- Templates: `PROMPT_TEMPLATE_UNKNOWN`, `PROMPT_TEMPLATE_VERSION_UNKNOWN`,
  `PROMPT_TEMPLATE_ACTIVE_MISSING`, `PROMPT_TEMPLATE_HASH_MISMATCH`,
  `PROMPT_TEMPLATE_DUPLICATE_CONTENT`, `PROMPT_TEMPLATE_VARIABLE_UNKNOWN`,
  `PROMPT_TEMPLATE_VARIABLE_MISSING`, `PROMPT_TEMPLATE_CONTENT_UNSAFE`,
  `PROMPT_TEMPLATE_CONFIRMATION_REQUIRED`,
  `PROMPT_TEMPLATE_ROLLBACK_UNAVAILABLE`.
- Proposal inbox: `PROPOSAL_TOO_LARGE`, `PROPOSAL_MALFORMED`,
  `PROPOSAL_DUPLICATE`, `PROPOSAL_CONFLICT`,
  `PROPOSAL_ASSIGNMENT_SUPERSEDED`, `PROPOSAL_ASSIGNMENT_EXPIRED`,
  `PROPOSAL_WORKER_ADAPTER_MISMATCH`, `PROPOSAL_SESSION_UNKNOWN`,
  `PROPOSAL_JOB_NOT_ACTIVE`, `PROPOSAL_QUARANTINED`.

## PRI5 extraction validation, coverage, and duplicate commands

PRI5 stages are implemented in `chunking.py`, `scripture_mapping.py`,
`classification.py`, `grounding.py`, `duplicates.py`,
`synthetic_extraction.py`, and `extraction_pipeline.py`. The PRI5 prompt
template is tracked as `research_extraction_v2.txt` and lazily seeded as
`research-extraction-pri5` on first PRI5 enqueue so PRI4 base template history,
hashes, and tests remain unchanged. Schema version remains `1.0`; optional
proposal `chunk_coverage` and observation `research_trail_relationships` fields
are validated structurally.

Commands:

```sh
python tools/podcast_research.py queue enqueue --source <id> --episode <episode-id> \
  --adapter freebuff-interactive --template-id research-extraction-pri5 \
  --batch-size 1 --budget-minutes 45 --json
python tools/podcast_research.py queue next-prompt --job <job-id> --json
python tools/podcast_research.py queue ingest --job <job-id> --json
python tools/podcast_research.py queue coverage --job <job-id> --json
python tools/podcast_research.py queue validate --job <job-id> --json
python tools/podcast_research.py queue duplicates --job <job-id> --json
```

`queue coverage` reports recorded chunk coverage and unprocessed chunks for a
job and flags any completion claim not supported by coverage. `queue validate`
runs deterministic classification, grounding, constraint, and duplicate reports
over immutable accepted checkpoints; `--no-duplicate-history` avoids adding
history events. `queue duplicates` runs duplicate/conflict detection over
accepted observations and persists append-only duplicate history unless
`--no-history` is used. These commands write only under the isolated state root;
reports never grant `reviewed` or publication eligibility.

### PRI5 local state layout additions

| Local path | Contents |
|---|---|
| `validation/queue/<job-id>/<episode-key>/rNNNN.json` | Deterministic automated validation report for each accepted checkpoint revision. |
| `validation/queue/<job-id>/<episode-key>/episode.json` | Deterministic per-episode automated validation summary. |
| `validation/queue/<job-id>/job.json` | Deterministic job-level validation summary and flags. |
| `duplicates/history.jsonl` | Append-only duplicate/conflict candidate history with reason codes and no-auto-delete/combine flags. |

### PRI5 error code families

- Chunk extraction and validation: `PROPOSAL_CHUNK_COVERAGE_INVALID`,
  `PROPOSAL_CHUNK_COVERAGE_DUPLICATE`, `PROPOSAL_CHUNK_OVERLAP`,
  `PROPOSAL_CHUNK_OUT_OF_SCOPE`, `EXTRACTION_CHUNK_PLAN_INVALID`,
  `EXTRACTION_TEMPLATE_REQUIRED`, `TRAIL_RELATIONSHIP_INVALID`.
- Grounding: `GROUNDING_LOCATOR_UNRESOLVED`, `GROUNDING_CLAIM_COVERAGE_LOW`,
  `GROUNDING_RELATIONSHIP_NOT_FOUND`, `GROUNDING_SPEAKER_UNCONFIRMED`,
  `GROUNDING_AUTOMATED_ONLY`.
- Duplicates and reports: `DUPLICATE_OBSERVATION_ID`, `DUPLICATE_CONTENT`,
  `NEAR_DUPLICATE_CONTENT`, `DUPLICATE_HISTORY_EVENT`,
  `VALIDATION_REPORT_INVALID`.

## Limitations

- PRI2 performs structural validation only. PRI3 adds mocked-test discovery,
  metadata verification, authorized acquisition, and deterministic
  normalization. PRI4 adds queue orchestration, prompt templates, adapters,
  proposal inbox validation, and recovery. PRI5 adds model-independent
  extraction contracts, Scripture mapping, classification, deterministic source
  grounding, resumable chunk coverage, and duplicate detection using synthetic
  fixtures/adapters only. None of these phases calls production AI services,
  performs real research extraction, implements the Research Console UI,
  generates public artifacts, or ingests real research; grounding is automated
  and never grants human review.
- PRI3 normalizes UTF-8 text extracted from PDF/form-feed pages, plain text,
  HTML, and timed text markers. It does not parse raw PDF binary streams. A
  same-URL transcript content change at acquisition requires metadata/URL
  change or an explicit `--force` refresh; unchanged metadata and URL skip
  acquisition without a network request. Changed bytes then create a new
  revision.
- Naked Bible legacy observations lack recorded transcript checksums and
  proposal hashes; the compatibility mapping records `null` for those values
  instead of fabricating hashes. Legacy page locators are parsed from existing
  machine-readable `source_locator` text.
- The synthetic fixture public artifact and synthetic authorization decisions
  are for tests only. They do not authorize a beta channel or claim real rights
  permission.
- The existing Naked Bible deterministic public-beta rebuild still requires
  the private local transcript cache and is skipped with its existing reason
  when that cache is absent.
- Benchmark evidence, if later collected, belongs under the existing ignored
  `.bhf-benchmark-evidence/` root, outside the release path-sanitization scan
  scope. Private stage state uses the ignored state root and is never deployed.
