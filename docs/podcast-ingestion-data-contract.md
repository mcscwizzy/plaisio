# PLAISIO podcast research data contract

Status: PRI1 proposal updated by the PRI2 implementation and extended with
optional PRI5 extraction/chunk-coverage fields without changing Naked Bible
data or public artifacts. The contract paths, schemas, validators, fixtures,
and Naked Bible compatibility adapter are implemented; PRI5 adds optional
`chunk_coverage` and `research_trail_relationships` and deterministic grounding,
classification, and duplicate reports under ignored state. The
proposed private, local-only PLAISIO Research Console uses these validators in
its structured observation editor and editorial review pages; the public
runtime uses only validated deterministic public artifacts. Structural
validation is not source-grounding verification; see
[PRI2 contract resolutions](#pri2-contract-resolutions).

All examples in this document are **synthetic**. Names, URLs under
`example.invalid`, identifiers, hashes, dates, timestamps, and speakers are
placeholders. They do not describe a real podcast, episode, person, or
transcript. Scripture reference names are shown only to illustrate normalized
formatting.

## Design rules

1. Never fabricate a Scripture reference, quotation, speaker, timestamp, page
   number, or scholarly citation.
2. Keep a speaker's argument separate from independently verified evidence.
3. Normalize all Scripture references through
   `framework/canonical_library/scripture.py` before acceptance.
4. Preserve provenance and revision fingerprints for every source, episode,
   transcript normalization, proposal, and public artifact.
5. Treat acquisition, processing, quotation, and publication as independent
   rights decisions.
6. Keep podcast observations separate from authoritative CKL scholarship.
7. Keep draft/private data out of tracked public artifacts.
8. Fail closed when a required field, locator, rights decision, or review is
   missing.

## Schema versioning

Every contract object carries `schema_version`. The initial universal schema
version is `"1.0"`. Existing Naked Bible archive schema `"2.0"` and public beta
artifact schema `"1.0"` are not changed by this proposal. Compatibility mapping
describes how Naked Bible records map into the universal model without changing
their stored form or public output.

- MAJOR: incompatible field or meaning changes.
- MINOR: additive optional fields.
- PATCH: validation or documentation corrections without data changes.

Approved PRI2 paths: schemas are tracked under
`framework/research/podcasts/schema/*.schema.json` (source registry, source,
episode, proposal, observation, locator, rights decision, public artifact).
The tracked registry lives at `framework/research/podcasts/sources.json`.
Implementation code lives under `framework/research/podcasts/`, the read-only
validation CLI is `tools/podcast_research.py`, and synthetic fixtures live
under `tests/fixtures/podcast_research/`. Authoring, schema versions, stable
identifiers, fingerprint rules, error codes, and validation commands are
documented in
[podcast ingestion registry and validation](podcast-ingestion-registry-and-validation.md).

## Stable identifiers

| Object | Format | Rule |
|---|---|---|
| `source_id` | lowercase slug, `[a-z0-9]+(-[a-z0-9]+)*` | Stable for the whole source lifetime. The existing Naked Bible compatibility ID is `naked-bible-podcast`. |
| `series_id` | `<source_id>:<slug>` | Stable within a source. A source may have multiple series. |
| `season_id` | `<series_id>:s<number>` | Stable season key. |
| `episode_id` | Existing `nbp-<12 hex>` preserved for Naked Bible; new sources use `<source_id>:ep-<stable-hash>` or another registry-declared stable prefix | Never reuse or renumber. The source-provided GUID (`source_guid`) is the primary new-source identity input, with canonical episode URL as fallback. Title is a fallback only for URL-less and GUID-less legacy records. `episode_id_policy` declares the prefix/pattern. Controlled reconciliation preserves IDs when URLs or metadata change. |
| `speaker_id` | `<source_id>:person:<slug>` | Stable identity for a person in a source, linked to display name and optional guest metadata. |
| `observation_id` | `<source_id>:obs:<stable-slug>` | Stable after first creation. Existing Naked Bible observation IDs (for example `nb249-...`) are retained unchanged. |
| `proposal_id` | `<source_id>:prop:<job_id>:<episode_id>:<hash8>` | Tied to job and input fingerprint. |
| `job_id` | UUID or monotonically issued local ID | Local queue only. Not public. |
| `locator_id` | `<episode_id>:loc:<index>` | Optional stable key for a source locator. |

### Episode identity reconciliation

- New episodes record the source-provided RSS/feed GUID in `source_guid` when
  one exists. `derive_episode_id()` uses `source_guid` first, then the
  canonical episode URL, and uses a title only for a URL-less and GUID-less
  legacy record.
- `reconcile_episode_identity()` resolves an observed episode in this order:
  explicit `episode_id`, manual identity map, `source_guid`, then current URL
  or stored `identity_aliases`. A matched episode keeps its `episode_id` when
  the title, metadata, or official URL changes. Previous URLs and GUIDs are
  appended to `identity_aliases`.
- A manual identity map supports controlled operator reconciliation when a
  source changes identity without a GUID. The adapter never renumbers an
  existing episode automatically.
- Mapped Naked Bible episodes keep their legacy `nbp-<12 hex>` IDs. The
  compatibility adapter records `legacy_fields` for lossless round trips.

## Universal source registry

The registry is tracked source configuration. It contains no transcript text,
no audio, no private cache paths with secrets, and no draft observations. Large
collections may point to a tracked episode catalogue file through
`episode_catalogue_path`; small collections may include `episodes` inline. Both
forms use the same episode schema.

### Source record fields

| Field | Type | Required | Notes |
|---|---|---:|---|
| `schema_version` | string | yes | `"1.0"` |
| `source_id` | string | yes | Stable slug. |
| `collection_id` | string | yes | Stable collection key used by runtime source adapters. Naked Bible keeps `naked-bible-podcast`. |
| `podcast.name` | string | yes | Display name. |
| `podcast.publisher` | string \| null | yes | Publisher or rights-contact organization when known. Use null when unknown. |
| `podcast.hosts` | array of person objects | yes | May be empty only when unknown. Each has `person_id`, `name`, optional `role`. |
| `podcast.guests` | array of person objects | no | Known guests. Episodes may add episode-specific guests. Do not infer guests. |
| `podcast.official_website` | HTTPS URL | yes | Official source site. |
| `podcast.rss_feed_url` | HTTPS URL \| null | yes | Official feed when available. |
| `podcast.language` | string \| null | no | BCP 47 or null. |
| `podcast.series` | array | yes | At least one series object with `series_id`, `title`, optional `hosts`. |
| `official_hosts` | array of hostnames | yes | Allowlist for episode, media, transcript, and verification URLs. |
| `episode_id_policy` | object | no | Optional declared episode ID prefix/pattern and identity inputs (GUID, URL, legacy fallback). |
| `episode_catalogue_path` | repository-relative path \| null | conditional | Required when episodes are not inline. |
| `episodes` | array of episode objects | conditional | Inline small catalogues and synthetic fixtures. |
| `seasons` | array of season objects | no | Season metadata; episodes carry `season_number`. |
| `transcript` | object | yes | Availability policy, locator types, access method, and quotation limits. |
| `attribution` | object | yes | Required attribution text, display name, and source-link rule. |
| `rights` | object | yes | Four independent decision objects. |
| `provenance` | object | yes | Origin, discovery method, dates, notes, source review references. |
| `fingerprints` | object | generated | Podcast metadata hash, episode catalogue hash, last reviewed timestamp. |
| `adapter` | object | yes | Adapter ID and version. Core stages do not contain site-specific parsing. |
| `publication` | object | yes | Allowed channels, disclosure template, and optional public artifact path. |
| `revision` | integer | yes | Registry revision for this source. Increment when tracked configuration changes. |

### Synthetic registry example

```json
{
  "schema_version": "1.0",
  "source_id": "example-podcast",
  "collection_id": "example-podcast",
  "podcast": {
    "name": "The Example Scripture Podcast",
    "publisher": "Example Media (synthetic)",
    "hosts": [
      {"person_id": "example-podcast:person:host-one", "name": "Host One (synthetic)", "role": "host"}
    ],
    "guests": [
      {"person_id": "example-podcast:person:guest-one", "name": "Guest One (synthetic)", "role": "guest"}
    ],
    "official_website": "https://example-podcast.example.invalid/",
    "rss_feed_url": "https://example-podcast.example.invalid/feed.xml",
    "language": "en",
    "series": [
      {
        "series_id": "example-podcast:main-series",
        "title": "Main Series (synthetic)",
        "hosts": ["example-podcast:person:host-one"]
      }
    ]
  },
  "official_hosts": ["example-podcast.example.invalid"],
  "episode_catalogue_path": null,
  "seasons": [
    {"season_number": 1, "title": "Season One (synthetic)"}
  ],
  "episodes": [
    {
      "schema_version": "1.0",
      "episode_id": "example-podcast:ep-0001",
      "series_id": "example-podcast:main-series",
      "season_number": 1,
      "episode_number": 1,
      "title": "Synthetic Episode About a Passage",
      "publication_date": "2026-01-15",
      "episode_url": "https://example-podcast.example.invalid/episodes/0001",
      "media_url": "https://example-podcast.example.invalid/media/0001.mp3",
      "duration_seconds": 2520,
      "speakers": [
        {"person_id": "example-podcast:person:host-one", "role": "host"},
        {"person_id": "example-podcast:person:guest-one", "role": "guest"}
      ],
      "source_accessibility": "accessible",
      "metadata_verification_status": "verified",
      "verification_sources": ["https://example-podcast.example.invalid/episodes/0001"],
      "verified_at": "2026-01-20",
      "transcript": {
        "availability": "linked_unchecked",
        "official_url": "https://example-podcast.example.invalid/transcripts/0001.pdf",
        "locator_types": ["page", "timestamp"],
        "authorized_source_reference": "official public episode transcript"
      },
      "source_record_sha256": "0000000000000000000000000000000000000000000000000000000000000001",
      "revision": 1
    }
  ],
  "transcript": {
    "availability_policy": "official_link_only_until_rights_decided",
    "locator_types": ["page", "timestamp"],
    "acquisition_method": "official_public_url",
    "max_quotation_words": 0,
    "quotation_requires_permission": true
  },
  "attribution": {
    "display_name": "The Example Scripture Podcast (synthetic)",
    "required_text": "Synthetic example attribution: cite the podcast, episode title, speaker, and official episode link.",
    "source_link_required": true
  },
  "rights": {
    "acquisition": {
      "status": "unknown",
      "scope": "Obtain the official transcript for local research processing.",
      "evidence_ref": null,
      "decided_at": null,
      "decided_by": null,
      "notes": "Synthetic placeholder. No permission is claimed."
    },
    "processing": {
      "status": "unknown",
      "scope": "Process the transcript for research extraction, including AI-assisted processing.",
      "evidence_ref": null,
      "decided_at": null,
      "decided_by": null,
      "notes": "Synthetic placeholder. No permission is claimed."
    },
    "quotation": {
      "status": "unknown",
      "scope": "Publish any verbatim excerpt. Default limit is zero words.",
      "evidence_ref": null,
      "decided_at": null,
      "decided_by": null,
      "notes": "Synthetic placeholder. No permission is claimed."
    },
    "publication": {
      "status": "unknown",
      "scope": "Publish derived research observations, including offline/PWA availability.",
      "evidence_ref": null,
      "decided_at": null,
      "decided_by": null,
      "notes": "Synthetic placeholder. No permission is claimed."
    }
  },
  "provenance": {
    "origin": "official_archive",
    "discovered_via": "synthetic fixture",
    "discovered_at": "2026-01-20",
    "notes": "Synthetic registry entry for documentation and tests."
  },
  "fingerprints": {
    "podcast_metadata_sha256": "0000000000000000000000000000000000000000000000000000000000000002",
    "episode_catalogue_sha256": "0000000000000000000000000000000000000000000000000000000000000003",
    "last_reviewed_at": "2026-01-20"
  },
  "adapter": {
    "id": "generic-rss-html",
    "version": "1.0"
  },
  "publication": {
    "allowed_channels": ["draft_only"],
    "disclosure": "AI-assisted draft research derived from the synthetic example episode. Not formally reviewed scholarship. Transcript reuse permission is not verified.",
    "public_artifact_path": null
  },
  "revision": 1
}
```

### Episode fields

| Field | Type | Required | Notes |
|---|---|---:|---|
| `episode_id` | string | yes | Stable ID. |
| `series_id` | string | yes | Must exist in source `podcast.series`. |
| `season_number` | integer \| null | no | Season membership when known. |
| `episode_number` | integer \| null | no | Episode number within the series when known. |
| `title` | string | yes | Official title or observed page title. |
| `publication_date` | ISO date \| null | yes | Real calendar date only; null when not observed. |
| `episode_url` | HTTPS URL | yes | Must use an official host. |
| `media_url` | HTTPS URL \| null | yes | Official media URL when exposed. |
| `duration_seconds` | integer \| null | no | Positive seconds. Do not infer from text. |
| `duration_text` | string \| null | no | Original duration display text when preserved for compatibility. |
| `source_guid` | string \| null | no | Source-provided feed GUID, primary identity input for new episodes. |
| `identity_aliases` | array of strings | no | Previous URLs or GUIDs retained during controlled identity reconciliation. |
| `speakers` | array | no | Person references plus role (`host`, `guest`, `teacher`, `narrator`, `unknown`). |
| `contributors` | array of strings | no | Legacy-compatible contributor metadata. |
| `transcript.availability` | enum | yes | `not_linked`, `linked_unchecked`, `accessible`, `failed`, `restricted`. |
| `transcript.official_url` | HTTPS URL \| null | yes | Official transcript reference. |
| `transcript.locator_types` | array | yes | Supported locator types for this episode. |
| `transcript.authorized_source_reference` | string \| null | yes | How the authorized source was identified. No local path committed. |
| `source_accessibility` | enum | yes | `unchecked`, `accessible`, `failed`, `restricted`. |
| `metadata_verification_status` | enum | yes | `unverified`, `partially_verified`, `verified`. |
| `verification_sources` | array of HTTPS URLs | yes | Official sources actually inspected. |
| `verified_at` | ISO date \| null | yes | Date of verification. |
| `source_record_sha256` | hex string | generated | Fingerprint of source-controlled fields. |
| `revision` | integer | yes | Increments when observed metadata changes. |

### Transcript availability and authorized source references

- `not_linked`: no official transcript reference found.
- `linked_unchecked`: official link exists, not checked.
- `accessible`: official source can be accessed under the acquisition decision.
- `restricted`: source exists but access is restricted or unauthorized.
- `failed`: request or parse failed; keep error details local.
- Acquisition stores files only in the ignored local cache, with origin URL,
  retrieval time, HTTP status, content checksum, and rights decision reference.
- A public download link is not processing or publication permission.

### Rights decision object

Each of `acquisition`, `processing`, `quotation`, and `publication` uses the
same object.

| Field | Type | Notes |
|---|---|---|
| `status` | enum | `unknown`, `not_requested`, `requested`, `granted`, `denied`, `not_applicable`. |
| `scope` | string | Exact action covered. |
| `evidence_ref` | string \| null | Reference to recorded written permission or policy decision. Required when status is `granted` or `denied` or `not_applicable` needs justification. Do not embed private credentials or message bodies. |
| `decided_at` | ISO date \| null | Required for decided statuses. |
| `decided_by` | string \| null | Reviewer/operator role or name. |
| `notes` | string | Limits, attribution requirements, or uncertainty. |

Only `granted` permits the corresponding action. `not_applicable` requires a
recorded reason (for example, observation is independently written and contains
no transcript quotation, so quotation permission is not applicable). Decisions
are per source by default and may be overridden per episode with explicit
provenance.

## Normalized transcript document and refresh

- Supported authorized source content types: `text/plain`, `text/html`,
  `application/xhtml+xml`, `text/vtt`, `application/x-subrip`,
  `application/pdf`, and `application/x-pdf`. `application/x-pdf` normalizes to
  `application/pdf`.
- The normalizer version is `transcript-normalizer/1.1`. Raw PDF bytes use the
  deterministic extractor `pdf-transcript/1.0`. It preserves PDF page order,
  creates page locators (`start_page`), keeps an empty page entry in `page_count`
  when a real blank page exists, and records the `pdf_text_extracted` quality
  flag. Extraction fails closed with `TRANSCRIPT_MALFORMED`,
  `TRANSCRIPT_UNSUPPORTED` (encrypted PDFs, unsupported filters), or
  `TRANSCRIPT_EMPTY` for malformed, unsupported, or textless PDFs. Truncated
  streams, bad stream lengths, malformed Flate streams, and interrupted writes
  never create a completed normalization checkpoint.
- Page locator `basis_note` is "Page index from source page boundaries in the
  authorized source."
- `run_refresh` and CLI `refresh` re-fetch an acquired episode's same official
  transcript URL within the configured bound. Before comparing bytes, the
  existing cached blob is revalidated against its manifest checksum. A missing
  blob returns `CACHE_BLOB_MISSING`; a modified blob returns
  `CACHE_INTEGRITY_ERROR` with zero writes and no checkpoint changes.
- Refresh with identical bytes performs zero writes and creates no new
  acquisition or normalization revision.
- Refresh with changed bytes stores the new cache blob and manifest entry while
  keeping old blobs and entries, writes a new acquisition checkpoint revision
  (with `refresh: true`, new checksum, and `previous_checksum_sha256`), and keeps
  all earlier acquisition checkpoints. Normalization then creates a new revision
  and normalized document while preserving older normalized documents. The
  source registry revision is never modified.
- Refresh respects the acquisition authorization decision, pause state,
  `--limit`, `--offset`, `--only-episode`, and dry-run (zero writes and zero
  network requests).
- Cache manifest entries keep requested/final URL, redirects, retrieval time,
  HTTP status, content type, byte size, checksum, cache path, rights decision
  reference, and retrieval provenance.
- WebVTT and SRT normalization preserve cue start/end timestamps as timestamp
  locators. `WEBVTT`, `NOTE`/`STYLE`/`REGION` blocks, cue identifiers, cue
  indexes, and cue settings are structural markup and are not emitted as
  transcript text. SRT cue timestamps accept comma or period milliseconds.
- Authorized operator-assisted local transcript imports use CLI
  `import-local` / `run_local_import`. Acquisition must be `granted`; input
  files must be regular files inside `<state>/imports/<source_id>/` (no
  symlinks, traversal, or files outside that directory), with a supported
  content type. Imported bytes use the existing checksum-addressed cache and
  acquisition checkpoint contract, so normalization runs unchanged and
  processing rights remain enforced at normalization. Manifest entries record
  `acquisition_method: "operator_local_import"`, a `local_import` object (file
  name, relative import path, checksum, imported time, content type, provider,
  provider reference, operator-supplied flag), and `retrieval_provenance`
  (`network_request: false`). `origin_url` stays the official episode/transcript
  reference; provider references are provenance only and do not expand
  `official_hosts`. Re-importing identical bytes is idempotent with zero
  writes; changed bytes create a new acquisition revision and keep earlier
  blobs and checkpoints.

## Worker proposal envelope

Workers do not edit the archive or public files. They write one complete JSON
proposal file to the local inbox. The controller validates and ingests it.
Proposal files are private local state and are never committed.

### Envelope fields

| Field | Type | Required | Notes |
|---|---|---:|---|
| `schema_version` | string | yes | `"1.0"` |
| `proposal_id` | string | yes | Stable ID computed by controller or derived from job, episode, and file hash. |
| `job_id` | string | yes | Queue job ID. |
| `source_id` | string | yes | Must match job and registry. |
| `episode_id` | string | yes | Must be assigned to the job. |
| `prompt_sha256` | hex | yes | Hash of the prompt file used for the session. |
| `input_fingerprint` | hex | yes | Hash of registry revision, episode metadata, transcript hash, and prompt/schema version. |
| `session` | object | yes | Worker adapter, optional external session ID, optional model label, budget, start/end times. |
| `proposed_at` | ISO timestamp | yes | UTC timestamp from the worker or controller receipt. |
| `episode_coverage_notes` | string | no | Notes on episode portions inspected or not inspected. |
| `chunk_coverage` | array of objects | no | PRI5 optional recorded chunk coverage for assigned normalized chunks (`chunk_index`, `complete`, optional character/paragraph bounds). Partial proposals are accepted only for assigned chunks and leave episodes resumable; completion requires cumulative complete coverage. |
| `observations` | array of observation objects | yes | May be empty with a reason for non-research episodes. |
| `non_research_reason` | string \| null | conditional | Required when observations is empty. |

Session object:

```json
{
  "worker_adapter": "freebuff-interactive",
  "session_id": "synthetic-conversation-0001",
  "model_label": "unspecified",
  "budget_minutes": 45,
  "started_at": "2026-01-21T10:00:00Z",
  "ended_at": "2026-01-21T10:37:00Z"
}
```

`session_id` is optional and never required to continue a job. `model_label` is
recorded only when actually known; use `"unspecified"` otherwise. Never invent a
model name.

### Synthetic proposal example

```json
{
  "schema_version": "1.0",
  "proposal_id": "example-podcast:prop:job-0007:example-podcast:ep-0001:00a1b2c3",
  "job_id": "job-0007",
  "source_id": "example-podcast",
  "episode_id": "example-podcast:ep-0001",
  "prompt_sha256": "0000000000000000000000000000000000000000000000000000000000000004",
  "input_fingerprint": "0000000000000000000000000000000000000000000000000000000000000005",
  "session": {
    "worker_adapter": "freebuff-interactive",
    "session_id": "synthetic-conversation-0001",
    "model_label": "unspecified",
    "budget_minutes": 45,
    "started_at": "2026-01-21T10:00:00Z",
    "ended_at": "2026-01-21T10:37:00Z"
  },
  "proposed_at": "2026-01-21T10:36:12Z",
  "episode_coverage_notes": "Synthetic example. Inspected the synthetic normalized text from timestamp 00:10:00 to 00:20:00.",
  "observations": [
    {
      "schema_version": "1.0",
      "observation_id": "example-podcast:obs:0001",
      "source_id": "example-podcast",
      "episode_id": "example-podcast:ep-0001",
      "speaker": {
        "person_id": "example-podcast:person:host-one",
        "display_name": "Host One (synthetic)",
        "role": "host",
        "attribution_status": "registry_match"
      },
      "observation": "Synthetic example: the speaker presents a literary reading of the passage and distinguishes it from a historical reconstruction.",
      "speaker_argument": {
        "summary": "Synthetic example: the speaker argues that the passage's narrative structure supports a literary comparison.",
        "source_locators": [
          {
            "locator_id": "example-podcast:ep-0001:loc:0",
            "type": "timestamp",
            "start": "00:12:30",
            "end": "00:13:10",
            "official_source_url": "https://example-podcast.example.invalid/episodes/0001",
            "transcript_sha256": "0000000000000000000000000000000000000000000000000000000000000006",
            "basis_note": "Synthetic timestamp range in the style of the normalized transcript."
          }
        ]
      },
      "primary_scripture_references": ["Exodus 3"],
      "related_scripture_references": ["Acts 7:30-36", "Isaiah 6"],
      "scripture_relationships": [
        {
          "reference": "Exodus 3",
          "role": "primary",
          "relationship_type": "primary_passage",
          "relationship_basis": "explicit",
          "basis_note": "Synthetic example: the passage is named in the synthetic dialogue.",
          "source_locator_id": "example-podcast:ep-0001:loc:0"
        },
        {
          "reference": "Acts 7:30-36",
          "role": "related",
          "relationship_type": "explicit_cross_reference",
          "relationship_basis": "explicit",
          "basis_note": "Synthetic example: the speaker explicitly links this text to the primary passage.",
          "source_locator_id": "example-podcast:ep-0001:loc:0"
        },
        {
          "reference": "Isaiah 6",
          "role": "related",
          "relationship_type": "interpretive_association",
          "relationship_basis": "inferred",
          "basis_note": "Synthetic example: the speaker draws a thematic comparison without citing Isaiah 6.",
          "source_locator_id": "example-podcast:ep-0001:loc:0"
        }
      ],
      "research_subjects": ["biblical_narrative", "themes_biblical_connections"],
      "evidence_classifications": ["secondary_source_interpretation", "literary_observation"],
      "research_domain": "Synthetic example: biblical narrative and literary reading",
      "historical_cultural_context": "Synthetic placeholder: no independent historical claim is made in this example.",
      "original_language_observations": [
        {
          "language": "hebrew",
          "term": "synthetic-term",
          "observation": "Synthetic placeholder for an original-language observation.",
          "qualification": "Synthetic example only; not a real lexical claim."
        }
      ],
      "interpretive_qualifications": [
        "Synthetic example: the literary reading does not settle the historical question."
      ],
      "competing_interpretations": [
        {
          "position": "Synthetic alternative reading used only for schema illustration.",
          "advocate_or_tradition": null,
          "speaker_assessment": "The synthetic speaker mentions but does not adopt this reading.",
          "basis_locator_id": "example-podcast:ep-0001:loc:0"
        }
      ],
      "verified_evidence": [],
      "evidence_boundary_note": "Synthetic example: all statements above describe the speaker's argument. No independent verification is claimed.",
      "ai_assisted": true,
      "ai_disclosure": "AI-assisted draft research derived from the synthetic episode. Not formally reviewed scholarship.",
      "source_grounding_status": "unverified",
      "duplicate_status": "unique",
      "review_status": "draft",
      "editorial_disposition": "pending",
      "publication_eligibility": "ineligible",
      "publication_status": "draft",
      "rights": {
        "acquisition": "unknown",
        "processing": "unknown",
        "quotation": "not_applicable",
        "publication": "unknown"
      },
      "provenance": {
        "source_registry_revision": 1,
        "source_record_sha256": "0000000000000000000000000000000000000000000000000000000000000001",
        "transcript_sha256": "0000000000000000000000000000000000000000000000000000000000000006",
        "normalization_engine_version": "1.0",
        "proposal_sha256": "0000000000000000000000000000000000000000000000000000000000000007"
      },
      "revision": 1
    }
  ],
  "non_research_reason": null
}
```

## Universal research observation schema

The observation object is the durable research record. Existing Naked Bible
fields stay stored in the existing archive. The universal record is the target
schema for new collections and for future compatibility projections.

### Required fields

| Field | Type | Rule |
|---|---|---|
| `schema_version` | string | `"1.0"`. |
| `observation_id` | string | Stable and unique. Never reuse. |
| `source_id` | string | Must exist in the source registry. |
| `episode_id` | string | Must belong to the source and have a verified metadata record. |
| `speaker` | object | `person_id`, `display_name`, `role`, and `attribution_status` (`registry_match`, `transcript_confirmed`, `unconfirmed`). Must match an episode/source person or be confirmed by grounding. Never infer from episode order. |
| `observation` | string | Concise, independently written research prose. No verbatim transcript reproduction. |
| `speaker_argument` | object | `summary` plus at least one source locator. Describes what the speaker argues. |
| `primary_scripture_references` | array of strings | Normalized references with `role: primary` relationships. May be empty only for an explicitly general-research record. |
| `related_scripture_references` | array of strings | Normalized references with `role: related` relationships. |
| `scripture_relationships` | array of objects | One per reference. Fields: `reference`, `role` (`primary` \| `related`), `relationship_type`, `relationship_basis` (`explicit` \| `inferred`), `basis_note`, optional `source_locator_id`, optional `grounding_status`, optional `association_status`. |
| `research_trail_relationships` | array of objects | Optional PRI5 research trail candidates (`target_type`, `target_id`, relationship type/basis, optional basis note/locator), structurally validated for later human review; never published automatically. |
| `research_subjects` | array of subject IDs | Must use the shared `research_subjects.py` subject IDs. |
| `evidence_classifications` | array of enums | At least one. Allowed values reuse Naked Bible enumerations: `secondary_source_interpretation`, `secondary_source_report_of_evidence`, `textual_observation`, `historical_context`, `literary_observation`, `language_observation`, `theological_interpretation`, `other`. |
| `research_domain` | string | Concise domain label used for subject classification compatibility. |
| `historical_cultural_context` | string | Concise context statement or explicit note that none is claimed. Never invent context. |
| `original_language_observations` | array of objects | May be empty. Each object: `language` (`hebrew`, `aramaic`, `greek`, `other`), optional `term`, `observation`, optional `qualification`, optional `source_locator_id`. |
| `interpretive_qualifications` | array of strings | May be empty only when the speaker offers no qualification; use explicit "none recorded" review note elsewhere, not invented content. |
| `competing_interpretations` | array of objects | May be empty. Each object: `position`, optional `advocate_or_tradition`, optional `speaker_assessment`, optional `basis_locator_id`. Do not invent advocates. |
| `verified_evidence` | array of objects | Independently verified facts. Each object: `statement`, `verification_status` (`verified`, `partially_verified`, `unverified`, `not_checked`), `verification_sources` (array of official/scholarly references actually inspected), optional `basis_locator_id`, optional `notes`. Empty when none exists. |
| `evidence_boundary_note` | string | Explicitly separates speaker argument from independently verified evidence. Required. |
| `ai_assisted` | boolean | True when any AI worker participated. |
| `ai_disclosure` | string | Required when `ai_assisted` is true. Must say AI-assisted and not formally reviewed unless a reviewer has approved a different accurate disclosure. |
| `source_grounding_status` | enum | `unverified`, `confirmed`, `clarification_required`, `insufficient`, `not_found`, `not_applicable`. Automatic status; never implies human review. |
| `duplicate_status` | enum | `unique`, `duplicate`, `overlap_review`, `withheld`. |
| `review_status` | enum | `draft`, `in_review`, `reviewed`, `rejected`. |
| `editorial_disposition` | enum | `pending`, `clarification_requested`, `approved`, `changes_requested`, `rejected`. |
| `publication_eligibility` | enum | `ineligible`, `pending_review`, `eligible`, `withheld`. |
| `publication_status` | enum | `draft`, `withheld`, `eligible`, `public_beta`, `community_beta`, `community_review`. |
| `rights` | object | Snapshot of four rights states (`acquisition`, `processing`, `quotation`, `publication`) at review/publication time. |
| `provenance` | object | Registry revision, source record hash, transcript hash, normalization version, proposal hash, verification engine version, publication builder version. |
| `revision` | integer | Observation revision. Increment on content or metadata change. |

### Locator fields

Locators support page, timestamp, chunk, and paragraph references. At least one
locator is required for an observation and for each explicit Scripture
relationship unless the record is an explicitly general, unanchored draft with
`publication_eligibility: ineligible` and `withheld` status.

| Locator type | Fields | Validation |
|---|---|---|
| `page` | `start_page`, optional `end_page`, `official_source_url`, `transcript_sha256`, optional `excerpt` | Page is a positive integer within the normalized source. End page must be >= start. Existing format `Official transcript, pp. 11–17` maps to this. |
| `timestamp` | `start` (`HH:MM:SS` or `MM:SS`), optional `end`, `official_source_url`, `transcript_sha256`, optional `excerpt` | Start must be >= 0 and <= episode duration when duration is known. End must be >= start. Do not invent a timestamp. |
| `chunk` | `chunk_index`, optional `char_start`, `char_end`, `official_source_url`, `transcript_sha256` | Used for normalized sources without page or audio timestamps. |
| `paragraph` | `paragraph_start`, optional `paragraph_end`, `official_source_url`, `transcript_sha256` | Used for text sources with stable paragraph indexing. |

Quotation rule: `excerpt` is allowed only when the quotation rights decision is
`granted` for the source or episode and its length is within the recorded limit.
Otherwise `excerpt` is absent. The default quotation limit is zero words.

### Explicit versus inferred Scripture relationships

- `relationship_basis: "explicit"` requires the relationship type to be
  `primary_passage`, `explicit_cross_reference`, or `supporting_scripture`, and
  requires a locator where the passage or reference is actually stated.
- `relationship_basis: "inferred"` is required for
  `literary_theological_connection`, `comparative_context`, and
  `interpretive_association`. It must be labeled as an inferred association in
  the observation and basis note.
- An explicit passage citation never becomes inferred solely because the
  speaker's interpretation is contested. Conversely, an inferred thematic link
  must never be stored as an explicit cross-reference.
- `primary_scripture_references` must equal the set of relationship references
  with `role: primary`. `related_scripture_references` must equal the set with
  `role: related`. A reference may not appear in both roles.
- References must equal the canonical output of
  `format_scripture_reference(parse_scripture_reference(...))` with the
  repository alias lookup. No unnormalized book names, ranges, or punctuation.

### Evidence boundary

The schema makes the source claim and independent evidence separate:

- `speaker_argument.summary` states what the speaker argues.
- `observation` is an independently written succinct research observation. It
  attributes interpretation to the speaker and does not present it as settled
  fact.
- `verified_evidence` lists only facts independently checked against a named
  source. `verification_status: unverified` or `not_checked` must be shown as
  unverified in review displays.
- `evidence_boundary_note` states the boundary in plain language for reviewers
  and readers.
- A record with no independent evidence must keep `verified_evidence: []` and
  must not label the speaker's argument as verified evidence.

### Status model

| Dimension | Values | Who sets it |
|---|---|---|
| Metadata verification | `unverified`, `partially_verified`, `verified` | Stage 2 automated + human inspector for manual facts |
| Source accessibility | `unchecked`, `accessible`, `failed`, `restricted` | Stage 2/3 |
| Transcript availability | `not_linked`, `linked_unchecked`, `accessible`, `failed`, `restricted` | Stage 2/3 |
| Rights acquisition | `unknown`, `not_requested`, `requested`, `granted`, `denied`, `not_applicable` | Rights reviewer |
| Rights processing | same | Rights reviewer |
| Rights quotation | same | Rights reviewer |
| Rights publication | same | Rights reviewer |
| Grounding | `unverified`, `confirmed`, `clarification_required`, `insufficient`, `not_found`, `not_applicable` | Stage 9 automated |
| Editorial review | `draft`, `in_review`, `reviewed`, `rejected` | Human reviewer only |
| Publication eligibility | `ineligible`, `pending_review`, `eligible`, `withheld` | Human reviewer or deterministic gate |
| Publication status | `draft`, `withheld`, `eligible`, `public_beta`, `community_beta`, `community_review` | Publication builder |

Evaluation rules:

- No automatic process can set `review_status: reviewed`, `reviewed_by`, or
  `publication_eligibility: eligible`.
- A `reviewed` observation requires `reviewed_by` and `reviewed_at`.
- `publication_eligibility: eligible` requires `review_status: reviewed`.
- A public beta channel requires an explicit source publication policy and
  disclosure, and is never labeled formally reviewed scholarship.
- Unknown or denied rights block the corresponding public use. A record can be
  stored privately as a draft with rights `unknown`; it cannot be published.

## PRI2 contract resolutions

These PRI1 ambiguities are resolved in the PRI2 implementation and synthetic
fixtures.

1. **Scripture field consistency.** `primary_scripture_references` must equal
   the set of `scripture_relationships` entries with `role: primary`.
   `related_scripture_references` must equal the set with `role: related`. A
   reference may not appear in both arrays. The synthetic observation and
   public artifact examples include every relationship reference (including
   `Isaiah 6`) in the matching array. The validator returns
   `SCRIPTURE_ARRAY_MISMATCH` or `SCRIPTURE_ROLE_CONFLICT`.
2. **Canonical fingerprints.** Canonical JSON is UTF-8 with sorted keys,
   compact separators, and no ASCII escaping. A self-referencing hash field is
   excluded from its own hash input, and derived hash fields are excluded where
   documented:
   - `podcast_metadata_sha256`: hash of the source `podcast` metadata object.
   - `episode_catalogue_sha256`: hash of stored catalogue records with each
     record's `source_record_sha256` excluded, sorted by stable episode ID.
   - `episode.source_record_sha256`: hash of the episode record excluding its
     own `source_record_sha256`. Legacy Naked Bible episode hashes keep their
     existing stored values for compatibility.
   - `proposal_sha256`: hash of the proposal envelope excluding the top-level
     `proposal_sha256` and each observation's `provenance.proposal_sha256`, so
     the hash is not circular. Existing envelope fields are all included.
   - `prompt_sha256` and `transcript_sha256`: raw file-byte SHA-256 hashes.
   - `input_fingerprint`: canonical hash of registry revision, episode ID,
     episode source hash, transcript hash, prompt hash, and schema version.
   The validator returns `FINGERPRINT_STALE` or `FINGERPRINT_INVALID`.
3. **Structural validation versus source grounding.** Structural validation
   proves only that fields, identifiers, enums, cross-field rules, locators,
   rights decisions, and review gates are conformant. Valid JSON and a
   `registry_match` speaker do not prove an observation is accurate or grounded
   in a transcript. `source_grounding_status` is an independent automated
   field; the validator never upgrades it to `confirmed` and never sets
   `review_status: reviewed` or `publication_eligibility: eligible`. A
   `transcript_confirmed` speaker requires a separately supplied
   transcript-confirmed identity (`OBSERVATION_SPEAKER_NOT_TRANSCRIPT_CHECKED`
   otherwise). Actual locator, speaker, and relationship grounding is Stage 9
   (PRI5). `evidence_boundary_note` and `verified_evidence` keep speaker
   argument separate from independently checked facts.
4. **Stable episode identifiers.** See [Episode identity
   reconciliation](#episode-identity-reconciliation). Source GUIDs and
   controlled identity reconciliation preserve IDs when metadata or official
   URLs change. Existing Naked Bible IDs are never reused or renumbered.
5. **Structured errors.** Validators return deterministic lists of
   `{code, path, message, details?}` objects. The stable error code list and
   CLI commands are in [podcast ingestion registry and
   validation](podcast-ingestion-registry-and-validation.md).

## Validation rules for the validator

The PRI2 validator implements these checks in
`framework/research/podcasts/validators.py` and returns structured errors:

1. Registry schema validation:
   - unique `source_id` and `collection_id`;
   - HTTPS official website and feed URLs;
   - every URL host is in `official_hosts`;
   - every episode `series_id` exists;
   - episode IDs are unique within all sources and use the registry-declared
     prefix or hash rule;
   - dates are real ISO dates; durations are positive;
   - rights decisions use valid enums; `granted`/`denied`/`not_applicable`
     require evidence and date;
   - fingerprints match the current registry content.
2. Proposal envelope validation:
   - job/source/episode/input fingerprint match the queue assignment;
   - `prompt_sha256` and `proposal_sha256` match files;
   - no out-of-scope episode ID;
   - atomic file complete and valid JSON;
   - `observations` empty requires `non_research_reason`.
3. Observation validation:
   - IDs and references follow the identifier rules;
   - source and episode exist and belong together;
   - speaker exists in the episode/source person list or is marked unconfirmed
     pending transcript verification;
   - every observation has at least one valid locator;
   - timestamp locators fit within known duration and are ordered;
   - page locators are positive and within known page count when available;
   - all Scripture references are normalized and unique;
   - relationship basis and type combinations follow the rules above;
   - primary and related reference arrays match relationship sets;
   - `research_subjects` and `evidence_classifications` use allowed enums;
   - interpreted relationships include qualifications where applicable;
   - `verified_evidence` entries cite real verification sources and statuses;
   - `ai_assisted: true` requires a non-empty disclosure; no fabricated model
     label or session ID;
   - verbatim overlap scanner rejects any excerpt or observation that matches
     more than the configured word threshold (existing Naked Bible beta uses
     12-word windows and removes overlap);
   - reviewed records require reviewer identity/date;
   - publication eligibility requires review and allowed publication status;
   - publication requires the relevant rights decisions and source policy;
   - old records remain valid and are not silently upgraded.
4. Determinism and safety:
   - dry-run performs no writes;
   - repeated validation of unchanged input returns the same result;
   - no validator reads a transcript from a tracked path or writes secrets;
   - a missing or invalid source fails only that source.

## Naked Bible compatibility mapping

The compatibility adapter must preserve all existing values and public output.
Mapping is descriptive for PRI2; no existing archive file changes in PRI1.

| Naked Bible field | Universal mapping | Compatibility rule |
|---|---|---|
| `episodes[].id` (`nbp-...`) | `episode_id` | Preserve exactly. |
| `episode_number`, `title`, `duration`, `publication_date` | episode fields | Preserve; parse `duration` text to seconds only when determinable without guessing. |
| `speakers`, `contributors` | episode people / legacy contributors | Preserve strings; do not convert reviewer-unconfirmed strings into verified person identities without evidence. |
| `episode_url`, `audio_url`, `transcript_url` | episode URLs | Preserve; official host allowlist remains Naked Bible hosts. |
| `source_accessibility`, `metadata_verification_status`, `transcript_availability` | same-named enums | Preserve. |
| `transcript_redistribution_rights` | legacy rights field; universal four decisions initialized to `unknown` unless explicit evidence exists | Do not infer permission. Keep global `rights_reuse_status: transcript_reuse_not_verified`. |
| `research_processing_status`, `observation_review_status`, `publication_eligibility`, `observation_review_states` | status dimensions | Preserve exactly. |
| `observations[].id` | `observation_id` | Preserve exactly. |
| `speaker` | `speaker.display_name` with `attribution_status` from grounding | Preserve display string. |
| `official_source_url` | baseline official source URL | Preserve. |
| `source_locator` (`Official transcript, pp. 11–17`) | one or more `page` locators | Parse only the machine-readable form already used by the archive; never invent missing pages. |
| `original_explanation` | `observation` plus `speaker_argument.summary` | Preserve text. Existing wording stays unchanged in public artifacts. |
| `interpretive_qualifications` | same array | Preserve. |
| `competing_interpretations`, `comparative_literature` | `competing_interpretations`, verified context where appropriate | Preserve values; no new claims. |
| `scripture_relationships` | universal relationships | Preserve `relationship_type` and `reference`. Set `relationship_basis: explicit` only when the relationship type is explicit and grounding confirms explicit mention; otherwise use `inferred` or leave grounding unknown for review. `primary_passage` maps to `role: primary`; other types map to `role: related`. |
| `evidence_classification` | `evidence_classifications: [value]` | Preserve. |
| `research_domain` | same | Preserve. |
| `review_status`, `publication_status`, `reviewed_by`, `reviewed_at` | same/corresponding status fields | Preserve; never auto-promote. |
| `automated_grounding`, `verification_status` | `source_grounding_status` plus provenance details | Preserve automated status and history. |
| `beta_disclosure` | `ai_disclosure` | Preserve exact text for public beta artifacts. |
| `anchor_status: withheld_no_supported_passage` | draft with no Scripture relationships and `publication_eligibility: ineligible` | Preserve the withheld unanchored-draft rule. |
| Research trails | separate trail records with `source_id` | Preserve existing trail schema and public trail filtering. |

The adapter must also produce a lossless round-trip check for existing Naked
Bible public artifacts: reading the current archive through the adapter and
generating the existing public projections must produce byte-identical output
when inputs and rules are unchanged.

PRI2 implements this in `framework/research/podcasts/naked_bible_adapter.py`
and `tests/test_podcast_research_pri2.py`. The adapter is read-only and never
writes the archive or public files. Legacy-only fields are retained in
`legacy_fields` for exact round-trip reconstruction. Legacy Naked Bible
episode hashes, IDs, review state, publication status, disclosures, and labels
are preserved unchanged.

## Public artifact contract

Public podcast artifacts are deterministic, read-only JSON files. Each source
has an audit manifest and a public projection. A shared dataset manifest lists
all public podcast artifacts, their hashes, source registry revision, record
counts, rights summary, and builder version. The existing Naked Bible public
files keep their current schema and paths.

Proposed public projection fields per observation:

- public observation ID, source ID, episode ID, speaker display name and role;
- concise observation text, speaker-argument label, and evidence-boundary note;
- primary and related normalized Scripture references and relationship metadata;
- evidence classifications, research subjects, qualifications, competing
  interpretations, original-language observations where public;
- official source URL and locator (page/timestamp) without transcript body;
- attribution and attribution text;
- AI-assisted disclosure and publication channel label;
- rights statement for the published uses;
- publication status and review label;
- dataset/source revision and artifact build version.

The PRI2 validator `validate_public_artifact` checks this universal public
artifact contract. Existing Naked Bible public artifacts keep their current
schema, paths, labels, and legacy validator behavior.

Public artifacts must not include:

- transcript text, audio, or long verbatim excerpts;
- private queue data, prompts, proposal files, reviewer identities not approved
  for public display, rights evidence bodies, or local paths;
- draft records unless the source policy explicitly defines a labeled beta
  channel (matching the existing Naked Bible public beta behavior);
- unreviewed records labeled as reviewed scholarship.

Synthetic public projection fragment:

```json
{
  "schema_version": "1.0",
  "source": {
    "source_id": "example-podcast",
    "name": "The Example Scripture Podcast (synthetic)",
    "attribution": "Synthetic example attribution.",
    "rights_statement": "Transcript reuse permission is not verified. Synthetic example only."
  },
  "dataset": {
    "registry_revision": 1,
    "source_artifact_version": "example-podcast-2026-01-21",
    "builder_version": "1.0"
  },
  "observations": [
    {
      "observation_id": "example-podcast:obs:0001",
      "episode_id": "example-podcast:ep-0001",
      "episode_title": "Synthetic Episode About a Passage",
      "speaker": {"display_name": "Host One (synthetic)", "role": "host"},
      "observation": "Synthetic example: the speaker presents a literary reading of the passage and distinguishes it from a historical reconstruction.",
      "speaker_argument_summary": "Synthetic example: the speaker argues that the passage's narrative structure supports a literary comparison.",
      "evidence_boundary_note": "Synthetic example: all statements describe the speaker's argument. No independent verification is claimed.",
      "primary_scripture_references": ["Exodus 3"],
      "related_scripture_references": ["Acts 7:30-36", "Isaiah 6"],
      "scripture_relationships": [
        {
          "reference": "Exodus 3",
          "role": "primary",
          "relationship_type": "primary_passage",
          "relationship_basis": "explicit"
        },
        {
          "reference": "Acts 7:30-36",
          "role": "related",
          "relationship_type": "explicit_cross_reference",
          "relationship_basis": "explicit"
        },
        {
          "reference": "Isaiah 6",
          "role": "related",
          "relationship_type": "interpretive_association",
          "relationship_basis": "inferred"
        }
      ],
      "research_subjects": ["biblical_narrative", "themes_biblical_connections"],
      "evidence_classifications": ["secondary_source_interpretation", "literary_observation"],
      "interpretive_qualifications": ["Synthetic example: the literary reading does not settle the historical question."],
      "competing_interpretations": ["Synthetic alternative reading used only for schema illustration."],
      "original_language_observations": [],
      "official_source_url": "https://example-podcast.example.invalid/episodes/0001",
      "source_locators": [
        {"type": "timestamp", "start": "00:12:30", "end": "00:13:10"}
      ],
      "ai_assisted": true,
      "ai_disclosure": "AI-assisted draft research derived from the synthetic episode. Not formally reviewed scholarship.",
      "publication_status": "community_beta",
      "review_label": "Community beta · AI-assisted · not formally reviewed scholarship",
      "rights_statement": "Transcript reuse permission is not verified. Synthetic example only.",
      "provenance": {
        "source_registry_revision": 1,
        "proposal_sha256": "0000000000000000000000000000000000000000000000000000000000000007"
      }
    }
  ]
}
```

The synthetic example shows a beta label for schema illustration only. It does
not authorize a beta channel. The real source registry must set the allowed
channel and pass publication gates first.

## Storage and ownership contract

| Data | Location | Tracked? | Deployed? |
|---|---|---|---|
| Source registry and schemas | `framework/research/podcasts/` (`sources.json`, `schema/*.schema.json`, Python validators/adapter) | Yes | Needed by runtime only for source metadata; can be trimmed to public labels. PRI2 adds no production runtime import. |
| Reviewed public podcast artifacts | Future `bhf_web/data/podcasts/` plus existing Naked Bible files (PRI2 adds no new public artifacts) | Yes, after gates pass | Yes, explicitly listed in Vercel `includeFiles` and `MANIFEST.in`. |
| Naked Bible master archive | Existing `framework/research/naked_bible/archive.json` | Yes | No; not in Vercel include list. |
| Local queue, checkpoints, logs, history | `$BHF_PODCAST_STATE_DIR` or worktree `.bhf-data/podcast-research/` | No | No |
| Authorized transcript cache and normalized text | Local cache root outside Git (for example ignored worktree state or operator cache) | No | No |
| Worker prompts and proposal inbox | Ignored local state root | No | No |
| Transcripts, audio, credentials | Never committed or deployed | No | No |
| Synthetic test fixtures | `tests/fixtures/podcast_research/` | Yes, small, labeled synthetic | No (tests ignored) |

PRI3 fixes the local state layout under `$BHF_PODCAST_STATE_DIR` or
`.bhf-data/podcast-research/` as `checkpoints/`, `cache/`, `normalized/`,
`run-state/`, and `quarantine/`; see
[registry and validation](podcast-ingestion-registry-and-validation.md). PRI4
adds `queue.sqlite`, `prompts/<job-id>/`, `inbox/<job-id>/`,
`checkpoints/queue/<job-id>/`, and proposal/temp quarantine locations under the
same ignored state root. The tracked base prompt template exists only at
`framework/research/podcasts/prompt_templates/research_extraction_v1.txt`; local
template revisions and all proposal/queue state stay outside tracked repository
files. The contract requires the queue database and all stage state to live
outside the deployed bundle. Reader routes must not import the queue module.

## Relationship to existing BHF hermeneutical method

Podcast observations reuse the existing BHF method: establish what the speaker
says in context before connecting it to other passages or traditions, preserve
uncertainty, label interpretation, distinguish direct evidence from inference,
and avoid invented authorities. The observation schema encodes this with
explicit speaker attribution, source locators, explicit/inferred relationship
labels, interpretive qualifications, competing interpretations, evidence
classifications, and an evidence boundary note. It does not add a new
hermeneutical rule set.
