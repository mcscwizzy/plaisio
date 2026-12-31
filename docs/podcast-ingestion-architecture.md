# PLAISIO podcast research ingestion architecture

Status: PRI1 architecture design with PRI2, PRI3, PRI4, PRI5, PRI6, PRI7,
PRI8, and PRI9 implementation notes. Later phases remain target design. No podcast transcripts, audio,
observations, or source records were acquired from real sources for these
phases. The delivery
roadmap has ten phases (PRI1-PRI10) and includes the PLAISIO Research Console as
a formal private, local-only deliverable. PRI2 resolves the registry/schema
paths as `framework/research/podcasts/`, the CLI entry point as
`tools/podcast_research.py`, and the synthetic fixtures as
`tests/fixtures/podcast_research/`; see the [PRI2 report](podcast-ingestion-pri2-report.md).
PRI3 implements stages 1-4 in `framework/research/podcasts/pipeline.py` with
`security.py`, `fetching.py`, `storage.py`, `adapters.py`, and `transcript.py`.
Stage state lives under the isolated ignored state root (default
`.bhf-data/podcast-research`). See the [PRI3 report](podcast-ingestion-pri3-report.md).
PRI4 implements the persistent queue and worker orchestration in
`framework/research/podcasts/queue.py`, `workers.py`, `prompts.py`, and
`orchestration.py`, with a tracked base prompt template under
`framework/research/podcasts/prompt_templates/research_extraction_v1.txt`.
Queue state, prompts, proposals, and checkpoints remain in the ignored local
state root; no production runtime imports these modules. See the
[PRI4 report](podcast-ingestion-pri4-report.md).
PRI5 implements Stages 5-9 validation and extraction contracts in
`framework/research/podcasts/chunking.py`, `scripture_mapping.py`,
`classification.py`, `grounding.py`, `duplicates.py`,
`synthetic_extraction.py`, and `extraction_pipeline.py`, with a lazy-seeded
`research-extraction-pri5` template v2. Validation reports and duplicate
history stay under the ignored local state root and never grant human review
or publication eligibility. See the
[PRI5 report](podcast-ingestion-pri5-report.md).
PRI6 implements editorial review, rights, eligibility, and publication artifact
services in `framework/research/podcasts/review_store.py`, `review.py`,
`rights.py`, `eligibility.py`, `publication.py`, `workspace.py`, and
`backend.py`, reusing the ignored local state root with a separate append-only
`review.sqlite` store. `ResearchBackend` is the reusable service facade for the
future Research Console; CLI commands in `tools/podcast_research.py` are a
presentation layer only. See the
[PRI6 report](podcast-ingestion-pri6-report.md).
PRI7 implements the private, local-only Research Console under
`tools/research_console/` with FastAPI, Jinja2, SQLite, and lightweight
JavaScript/CSS. It binds to `127.0.0.1:8790` by default, keeps private state
under the ignored state root, reuses `ResearchBackend` and
`PodcastQueueService`, and remains excluded from public runtime and deployment
packages. See the [PRI7 report](podcast-ingestion-pri7-report.md).
PRI8 hardens the console with Host/DNS-rebinding and request-size guards,
PLAISIO-grade security headers, path/symlink/filename restrictions, redacted
audits, and worker-proposal authorization rejection. It adds
`tools/research_console/git_workflow.py` for explicitly confirmed local branch,
commit, feature-branch push, and draft PR creation targeting `preview`, with
verified artifact preview, public path allowlist, protected-branch blocks, and
operation history; merge and protected-branch pushes do not exist. It also adds
honest worker states/recovery and synthetic smoke status, hardened backup
dry-run/rollback, and deployment exclusion coverage. See the
[PRI8 report](podcast-ingestion-pri8-report.md) and
[operational runbook](podcast-ingestion-operations-runbook.md).
PRI9 implements the read-only, registry-driven public podcast runtime adapter
(`bhf_web/services/podcast_public.py`), generic Research Library, Narrative
Explorer, trails, frontend source labels, and offline/PWA projection, plus
publication artifact validation and synthetic scale/packaging acceptance. See
the [PRI9 report](podcast-ingestion-pri9-report.md). PRI10 remains unstarted.

## Purpose and constraints

PLAISIO needs one reusable, source-independent ingestion framework for podcast
research. It must keep the existing Naked Bible Podcast collection working and
let future collections, including Forgotten Jesus and BEMA Discipleship, join
without a new ingestion engine.

The framework follows the existing repository rules:

- The Canonical Knowledge Library (CKL) stays the authoritative, reviewed
  research source. Podcast observations stay in a separate research layer.
- NE-9C curation and NE-10 passage bridge records stay read-only inputs.
- Existing Naked Bible identifiers, attribution, observations, research trails,
  disclosure text, and publication behavior stay intact.
- Transcript acquisition, processing permission, quotation permission, and
  publication authorization stay independent decisions.
- Nothing transcript-derived becomes public without the required review and
  rights decisions.
- Full transcripts, audio, private research artifacts, and credentials are not
  committed.
- Reader requests never process transcripts, call AI services, or write to a
  production database.
- CKP1-CKP5 performance and packaging guarantees stay protected.

PRI1 is an investigation and design phase only. It does not start PRI2, acquire
new transcripts, alter scholarly content, change production behavior, or weaken
CI gates.

See the companion documents:

- [Data contract](podcast-ingestion-data-contract.md)
- [Roadmap and acceptance criteria](podcast-ingestion-roadmap.md)
- [PRI1 report](podcast-ingestion-pri1-report.md)

The architecture defines two applications:

1. The **public PLAISIO runtime**, which serves deterministic read-only public
   projections. It never includes ingestion tools, private state, or the
   Research Console.
2. The **PLAISIO Research Console**, a private, local-only FastAPI and SQLite
   application for managing sources, ingestion, workers, review, rights,
   publication artifacts, backups, and explicitly authorized Git operations.
   It binds to localhost by default and is never deployed.

## Current infrastructure audit summary

The existing Naked Bible pipeline is a strong prototype for a universal
framework. Its components were inspected in the PRI1 worktree. The full
inventory and evidence are in the [PRI1 report](podcast-ingestion-pri1-report.md).

```text
Official archive page / local source cache
        |
        v
tools/naked_bible_research.py  (inventory, metadata, validation, export)
        |
        +--> framework/research/naked_bible/archive.json  (master draft archive)
        |          |
        |          +--> tools/naked_bible_verification.py (page grounding)
        |          +--> tools/naked_bible_consolidation.py / reconciliation.py
        |          +--> tools/naked_bible_batch_runner.py (Codex CLI proposals)
        |
        +--> bhf_web/data/naked_bible_public.json         (formal reviewed only)
        +--> bhf_web/data/naked_bible_public_beta.json    (audited beta projection)
        +--> bhf_web/data/naked_bible_community_beta.json (same current projection)
                     |
                     v
bhf_web/services/naked_bible.py
bhf_web/services/narrative_explorer.py
bhf_web/services/unified_research.py
bhf_web/services/research_trails.py
bhf_web/routes/naked_bible.py
```

Current baseline measurements from the repository:

| Area | Current state |
|---|---|
| Naked Bible archive | 479 episodes and 610 draft observations in `framework/research/naked_bible/archive.json` (about 7.84 MiB). All 610 observations are drafts; 95 have `publication_status: withheld`. |
| Public beta projection | 610 public beta observations and 20 research trails in `bhf_web/data/naked_bible_public_beta.json`. Community beta file is byte-identical to public beta. |
| Public formal projection | 479 catalogue episodes. No formally reviewed publication-eligible observations. |
| Rights state | `rights_reuse_status: transcript_reuse_not_verified`; every episode keeps `transcript_redistribution_rights: unknown`. No reuse permission is claimed. |
| Editorial preview | Opt-in local-only route gated by environment checks. It rejects Vercel and production-like runtimes. |
| Runtime lookup | `naked_bible.public_observations()` is cached by file stamp. The Unified Research Library uses one dataset-versioned public catalogue index with lazy filter, text, and reference layers and bounded snapshot invalidation. |
| Packaging | Vercel `includeFiles` explicitly includes the three Naked Bible public JSON files. Public data is about 6.99 MiB of a 216.36 MiB local static staged subtotal; generated CKL and Tyndale artifacts plus lexicon seeds dominate the package. |

### Reusable components to generalize

| Existing component | Reuse approach |
|---|---|
| `framework/canonical_library/scripture.py` parsing, alias lookup, normalization, and overlap checks | Reuse unchanged as the single Scripture reference validator. Add no parallel parser. |
| Stable identity and fingerprint helpers in `naked_bible_research.py` | Generalize canonical URL/title identity to namespaced source IDs and versioned content fingerprints. |
| Independent status dimensions (`source_accessibility`, `metadata_verification_status`, `transcript_availability`, `transcript_redistribution_rights`, `research_processing_status`, `observation_review_status`, `publication_eligibility`) | Promote to the universal schema and split rights into four independent decisions. |
| Reconciliation merge that refreshes source-controlled fields and preserves human review state | Generalize into per-stage incremental merge keyed by `source_id` + stable episode ID + input fingerprint. |
| Atomic JSON save with fsync, temporary replacement, and `.bak` recovery in `naked_bible_research.py` | Generalize into the checkpoint writer for registry, proposal, and artifact files. Keep file replacement atomic. |
| Bounded batch runner mechanics: exclusive lock, exception queue, retry isolation, dry-run, per-batch temporary directory, atomic archive write, interrupt recovery, per-run log | Reuse the mechanics and separate them from the Codex-specific worker and Naked Bible paths. |
| Source-grounding verification concepts: locator parsing, speaker check, relationship page checks, claim term coverage, automatic statuses that never imply human review | Generalize to timestamp, page, and chunk locators. Keep automatic verification distinct from editorial review. |
| Public beta audit and projection builder: deterministic export, audit manifest, disclosure text, verbatim overlap suppression, exclusion reasons | Generalize per source with source-specific audit rules and disclosure templates. Keep Naked Bible behavior byte-equivalent. |
| Editorial preview gating (`BHF_LOCAL_EDITORIAL_PREVIEW=1`, local/development environment only) | Generalize to multiple source IDs with the same fail-closed runtime checks. |
| Unified Research Library dataset-versioned index, reference span index, source-local failure isolation, cursor pagination, and facets | Extend the source adapter list and dataset signature. Do not add a second index or query path. |
| Research subject classification in `research_subjects.py` | Rename conceptually to a source-independent subject classifier while keeping the existing function as a compatibility wrapper. |
| Naked Bible read-only projection and file-stamp cache (`load_archive`, `load_public_beta`, `public_beta_signature`) | Generalize to a registry-driven source projection loader with the same bounded cache behavior. |

### Hardcoded Naked Bible assumptions to remove or isolate

| Location | Current assumption | Target handling |
|---|---|---|
| `tools/naked_bible_research.py` | One archive URL, host allowlist `nakedbiblepodcast.com`, title regex `Naked Bible N:`, ID prefix `nbp-`, `collection_id: naked-bible-podcast` | Move to registry-driven adapter configuration. Keep Naked Bible adapter output identical. |
| Archive schema | Episode-centric fields (`episode_number`, `duration`, `speakers`, `contributors`, `transcript_url`, `audio_url`), no podcast/series/season/publisher/host/guest model | Use the universal registry and episode schema. The Naked Bible adapter maps old fields without losing values. |
| Rights model | One episode field `transcript_redistribution_rights` and one global `rights_reuse_status` | Add four independent decisions: acquisition, processing, quotation, publication. |
| Client paths | `framework/research/naked_bible/archive.json`, three `bhf_web/data/naked_bible_*.json` files, hardcoded audit paths, `~/plaisio-source-cache/text`, `~/.local/state/plaisio-naked-bible-batch` | Use registry-declared artifact paths and isolated local state roots. Existing Naked Bible paths stay as the first adapter's compatibility paths. |
| Service and routes | `domain="naked_bible"`, source ID `naked_bible_podcast`, `/api/research/naked-bible/*`, navigation kind `naked_bible_observation` | Keep existing Naked Bible routes and IDs. Add a source-keyed adapter contract and new generic routes only when a later phase adds a public collection. |
| Narrative Explorer | `Domain` literal includes only `naked_bible` as the podcast domain; `_DOMAIN_ORDER`, `_OPTIONAL_DOMAIN_ORDER`, `_external_navigation`, `_external_sections` special cases | Introduce a generic podcast research source adapter while preserving the existing `naked_bible` projection shape and ordering. |
| Unified Research Library | Source label and record conversion for `naked_bible_podcast`; hardcoded source collection list | Read source descriptors from the registry and convert every published podcast observation through one generic converter. |
| Research Trails | `SOURCE_ID = "naked_bible_podcast"`, archive-specific snapshot and public trail checks | Generalize trail records to carry `source_id`; keep existing public trail shape and disclosure text. |
| Frontend | Hardcoded "Naked Bible Podcast" labels, browse links, and `source_id === "naked_bible_podcast"` branches | Use source labels from API metadata. Keep current labels for the Naked Bible source. |
| Batch runner | Hardcoded default `codex` command, prompt template, text directory, state directory, coverage directory, and local Git checkpointing | Replace with worker adapter configuration and state-root isolation. Do not commit worker outputs automatically. |
| Verification | PDF form-feed text pages, page-only locators (`Official transcript, p. 4`), Naked Bible coverage CSV layout | Support timestamp and page locators and generic locator formats while retaining page parsing for Naked Bible PDFs. |
| Public beta builder | Source-specific documentation paths and Naked Bible wording in disclosures | Keep Naked Bible wording unchanged through its adapter; future sources supply their own disclosure and audit rules. |
| Consolidation and reconciliation | One-off frozen snapshot hashes and Naked Bible audit directory | Preserve as historical Naked Bible tools. Do not present them as the generic engine. |
| Packaging | `vercel.json`, `MANIFEST.in`, and `scripts/validate_naked_bible_artifacts.py` name Naked Bible files directly | Keep Naked Bible entries unchanged. Add a registry manifest and a packaging validator before any new public artifact is deployed. |
| Integrity script | `scripts/check_research_integrity.py` validates only the Naked Bible archive and beta artifacts | Add a registry-driven validation step in a later phase without removing the Naked Bible checks. |

### Gaps

1. No universal source registry, podcast/series/season/episode model, or
   multiple-source namespace.
2. No RSS feed discovery, generic episode URL normalization, or series-level
   source provenance.
3. No rights decision model that separates acquisition, processing, quotation,
   and publication authorization.
4. No persistent local job queue, lease handling, per-episode history, or
   pause/resume/cancel/retry controls.
5. No model-independent worker adapter. The current runner is tied to the Codex
   CLI, one prompt template, and one output schema.
6. No timestamp locator support or generic locator validation.
7. No cross-source duplicate detection.
8. No generic public projection contract for multiple podcasts, generic routes,
   or generic Narrative Explorer and Research Library source adapters.
9. No dataset manifest that versions all podcast public artifacts together.
10. No CI coverage for multi-source podcast growth, multi-source packaging, or
    ingestion-stage resume behavior.
11. The local transcript cache and deterministic beta verify check are outside
    CI when the cache is absent. Future work must keep CI deterministic without
    committing transcripts.

## Target architecture

The design separates three trust and storage layers:

1. **Tracked source configuration and reviewed public artifacts.** A source
   registry and schema, plus only the reviewed public projection artifacts
   approved for deployment. No transcripts, audio, draft observations, or
   private state.
2. **Ignored local ingestion state.** A persistent SQLite job queue, stage
   checkpoints, proposal files, source cache, logs, and per-episode history.
   These live under a worktree-local ignored state root or an operator-chosen
   private path. They are never deployed or committed.
3. **Read-only runtime projections.** Deterministic public JSON artifacts and
   existing CKL/study sources. Reader requests read these projections only.

```mermaid
flowchart LR
    subgraph Sources["Podcast sources"]
        S1["Naked Bible Podcast"]
        S2["Forgotten Jesus"]
        S3["BEMA Discipleship"]
    end

    subgraph Config["Tracked configuration"]
        REG["Universal source registry\n+ JSON schemas"]
        ADP["Source adapters"]
    end

    subgraph Local["Ignored local state"]
        CACHE["Authorized source cache\n(transcripts, metadata snapshots)"]
        QUEUE["SQLite job queue\n+ leases + checkpoints"]
        PROMPT["Generated research prompts"]
        INBOX["Atomic proposal inbox"]
        HISTORY["Per-episode history + error logs"]
    end

    subgraph Pipeline["Independently executable stages"]
        ST1["1 Discovery"]
        ST2["2 Metadata verification"]
        ST3["3 Authorized acquisition"]
        ST4["4 Transcript normalization"]
        ST5["5 AI-assisted extraction"]
        ST6["6 Scripture validation"]
        ST7["7 Classification"]
        ST8["8 Duplicate detection"]
        ST9["9 Source grounding"]
        ST10["10 Editorial review"]
        ST11["11 Publication artifacts"]
    end

    subgraph Workers["Model-independent workers"]
        FB["Freebuff interactive session\n(primary)"]
        CLI["External CLI agent / local model"]
        FAKE["Fake test worker"]
    end

    subgraph Console["Private local-only Research Console (never deployed)"]
        UI["Local web UI on 127.0.0.1"]
        CSQL["Private SQLite\n(state, review, console data)"]
        GIT["Explicitly authorized\nbranch / commit / draft PR"]
        BAK["Local backup and recovery"]
    end

    subgraph Runtime["Read-only runtime"]
        PUB["Public podcast projections\n(tracked, deterministic)"]
        IDX["Dataset-versioned public index"]
        NE["Narrative Explorer"]
        RL["Research Library"]
    end

    S1 --> ADP
    S2 --> ADP
    S3 --> ADP
    ADP --> REG
    REG --> ST1
    ST1 --> ST2 --> ST3 --> ST4 --> ST5 --> ST6 --> ST7 --> ST8 --> ST9 --> ST10 --> ST11
    ST3 --> CACHE
    ST4 --> CACHE
    ST5 --> PROMPT
    PROMPT --> FB
    PROMPT --> CLI
    PROMPT --> FAKE
    FB --> INBOX
    CLI --> INBOX
    FAKE --> INBOX
    INBOX --> ST5
    ST5 --> QUEUE
    ST1 --> QUEUE
    ST2 --> QUEUE
    ST3 --> QUEUE
    ST4 --> QUEUE
    ST6 --> QUEUE
    ST7 --> QUEUE
    ST8 --> QUEUE
    ST9 --> QUEUE
    ST10 --> QUEUE
    ST11 --> PUB
    PUB --> IDX
    IDX --> RL
    PUB --> NE
    QUEUE --> HISTORY
    CKL["CKL (authoritative, read-only)"] --> NE
    CKL --> RL
    UI --> CSQL
    CSQL --> QUEUE
    CSQL --> GIT
    UI --> BAK
    UI -. "validated artifact only" .-> ST11
    UI -. "no runtime import" .-x Runtime
```

### Boundary rules

- Podcast data never enters CKL object JSON, CKL SQLite tables, CKL curations, or
  CKL manifests.
- Source adapters own discovery and source-specific parsing. Core stages own
  checkpoints, validation, classification, duplicate detection, grounding,
  review, and publication gates.
- The pipeline writes only to the ignored state root until an explicitly
  approved publication step emits a deterministic tracked artifact.
- Runtime services never import ingestion tools or the Research Console, open
  a transcript cache, or run a worker. They read public artifacts only.
- The Research Console is a separate local application. It reads and writes
  private state, invokes worker adapters on operator request, and emits only
  validated deterministic artifacts. The public deployment never includes its
  code, database, templates, or state.
- A missing or invalid source artifact fails only that source adapter in the
  Research Library. The existing source-local failure pattern stays.

## Universal source registry

The registry is tracked configuration, not private research data. A proposed
location is `framework/research/podcasts/sources.json` with schema
`framework/research/podcasts/schema/source-registry.schema.json`. Exact paths
are a PRI2 decision. The data contract defines all fields.

Each registry entry supports:

- stable `source_id` and podcast metadata: name, publisher, hosts, guests
  where exposed, official website, RSS feed URL;
- stable episode identifiers and optional season/episode numbers;
- publication date, episode URL, and media URL;
- transcript availability, official transcript URL or authorized reference,
  locator types, and access method;
- source provenance, rights decisions, attribution text, and source
  fingerprints;
- artifact paths and public projection policy for the source;
- adapter/parser version and visible revision metadata.

The registry supports multiple series without a new engine. Naked Bible uses a
compatibility adapter that reads the existing archive and maps its fields into
the universal schema. Future sources add a registry entry plus, at most, a
small site-specific discovery parser. They reuse the same stages, queue,
validators, and runtime adapters.

## Pipeline stages

Each stage is independently executable from a bounded queue selection and can
run in dry-run mode. Each stage records a checkpoint in the queue and a
per-episode history event. Existing output for an episode is never recomputed
when its input fingerprint is unchanged.

| Stage | Input | Output and checkpoint | Failure policy |
|---|---|---|---|
| 1. Episode discovery | Registry source feed and archive page | Episode candidates with stable IDs, URLs, dates, duration, transcript/media links, source fingerprint, `discovery` checkpoint | Retry bounded batch; record parse failures; preserve prior records. |
| 2. Metadata verification | Discovery output and official episode pages/feed | Verified/partially verified metadata with observable fields, verification sources, timestamps, no inferred speakers | Fetch only official origins; failures are checkpointed and skipped; retry explicit. |
| 3. Authorized source acquisition | Verified episode metadata, rights/acquisition decision, official transcript references | Local authorized source files and checksum manifest in ignored cache; `acquisition` decision recorded; bounded same-URL `refresh` revalidates cache checksum and preserves old revisions | Never download when acquisition is not authorized or reference is not official. Record reason codes. Changed refresh bytes create a new acquisition revision; unchanged bytes write nothing. |
| 4. Transcript normalization | Authorized local source files (`text/plain`, HTML, VTT, SRT, raw PDF) | Normalized text with stable page/chunk/timestamp anchors, source hash, parser version, quality flags, no transcript committed; raw PDF extraction preserves page order/locators | Quarantine unreadable/partial/encrypted/truncated files with an error log. Preserve source file checksum. Interrupted extraction leaves no partial checkpoint. |
| 5. AI-assisted research extraction | Normalized transcript, prompt package, assigned episode IDs | Structured proposal files in the inbox with worker/session metadata and input fingerprint | Worker proposal validated per episode; malformed or out-of-scope proposals quarantined; bounded retries. |
| 6. Scripture reference validation | Proposals and observation drafts | Normalized references using `framework/canonical_library/scripture.py`; explicit vs inferred relationship checks; invalid references rejected or returned for review | Reject unnormalized references; never repair by guessing. |
| 7. Research classification | Validated proposals | Research subjects, evidence classifications, context/language fields, primary and related Scripture separation | Unknown or unsupported classification remains draft with a validation error. |
| 8. Duplicate detection | Draft observations for the episode/source and cross-source fingerprints | Duplicate/overlap decision with evidence; rejected duplicates retained in history | Exact duplicate ID or content hash is idempotent; near-duplicates require editorial disposition. |
| 9. Source-grounding verification | Draft observation and normalized source | Automated grounding report: locator resolution, speaker support, term coverage, relationship support; never grants human review | Unconfirmed grounding keeps the record draft; marked for clarification or investigation. |
| 10. Editorial review | Grounded drafts and review queue | Human editorial disposition: `draft`, `in_review`, `reviewed`, `rejected`; reviewer identity and timestamp; independent publication decision | Only a human reviewer can mark reviewed or eligible. Rejections stay auditable. |
| 11. Publication artifact generation | Reviewed/eligible records, publication authorization, rights decisions, source policy | Deterministic public artifact, source manifest with fingerprints and dataset version, audit manifest, coverage report | Fail closed on invalid input, unresolved rights gate, missing review, or changed input. Must match deterministic rebuild. |

### Bounded batches, retries, checkpoints, and recovery

- Every stage selects a bounded batch. CLI flags include `--limit`, `--offset`,
  `--batch-size`, `--max-batches`, and `--source`.
- Stage execution never runs unbounded over all episodes. A batch commits
  independently and returns a summary with counts and next cursor.
- Retries use bounded attempts with backoff and explicit error classes.
  Authentication, usage-limit, and quota errors stop retries for the session and
  enter a paused state. They do not loop or bypass limits.
- Every atomic checkpoint records stage, source, episode, input fingerprint,
  parser/engine version, result hash, timestamp, and checkpoint schema version.
- Incremental updates compare the source record fingerprint and normalized
  transcript hash. Unchanged inputs skip downstream work. Changed inputs create
  a new revision without deleting prior history.
- Dry run selects targets, renders the plan, and reports would-be writes
  without changing checkpoint state, queue state, or tracked artifacts.
- Recovery scans for stale leases, temporary files, and uncommitted batch
  directories. It validates any complete proposal files, commits valid
  completed work, returns interrupted work to `queued` or `retry_wait`, and
  leaves partial files quarantined for inspection.
- A `SIGINT` or process loss mid-batch must not lose a completed episode
  checkpoint and must not duplicate an accepted proposal after resume.

## Local orchestration and Freebuff-first worker architecture

### Freebuff CLI investigation for PRI1

The local environment had `freebuff` version `0.2.39`. The documented local CLI
help and installed npm README were inspected. Web documentation was not
available during this phase. The observed documented surface is:

```text
freebuff [options] [command]

Commands: login, doctor, /import
Options:
  -v, --version
  --continue [conversation-id]   Continue from a previous conversation
  --cwd <directory>              Set the working directory
  --trust-agents                 Load repository .agents files and mcp.json without asking
  -h, --help                     Show help

freebuff doctor [--markdown] [--ask] [--json] [--full-paths] [--verbose]
```

Findings from the documented interface:

| Capability | PRI1 finding | Design consequence |
|---|---|---|
| Interactive coding-agent session | Yes. The CLI is a terminal coding agent. | Primary worker path is an operator-attended interactive session. |
| Non-interactive prompt execution | Not documented in `--help`. No prompt/exec/headless flag is shown. | Do not assume a headless command. Use the manual prompt-and-inbox workflow by default. |
| Session continuation | Documented `--continue [conversation-id]`. | A session can be resumed explicitly. The controller must still work when the operator cannot reuse conversation history, because state lives in checkpoints and prompts. |
| Structured output | No output schema or machine-readable final-message flag is documented for normal sessions. `doctor --json` is only a diagnostic report. | Prompt instructs the worker to write structured JSON proposal files to an atomic inbox. The controller validates files, not terminal text. |
| Timeout or session-budget flag | Not documented. | The controller enforces a configurable 45-50 minute work budget through prompt instructions, a session deadline, small batches, and per-episode checkpoints. It cannot rely on a CLI timeout flag. |
| Reported one-hour execution limit | Reported operational constraint from the operator. Not stated in the inspected CLI help or README. | Design for a 45-50 minute session work budget and treat the one-hour limit as a hard external safety margin. Do not start work that cannot checkpoint within the budget. |
| Automatic session chaining | Not documented as a supported headless workflow. | Disabled by default. Provide a manual "next session" prompt generation workflow. Enable automatic chaining only if an officially documented CLI capability later supports it. |
| Authentication and usage restrictions | CLI has a documented `login` command. Usage is free/ad-supported with provider limits. | Never store credentials in the repository, prompt files, queue, or logs. Never simulate authentication or bypass rate/usage limits. Stop and show a resumable prompt when limited. |
| Workspace policy loading | `--trust-agents` is documented for CI. | Do not pass it by default. Use isolated worktrees and explicit prompts. Audit changed files after every session. |

PRI1 conclusion: design for a Freebuff-first **operator-attended session
adapter** now, and keep automatic execution behind a declared capability. The
controller owns all durable state, so a new session can start from a generated
prompt without previous conversation history.

### Persistent SQLite job queue

The queue is local private state, for example
`$BHF_PODCAST_STATE_DIR/queue.sqlite`, defaulting to an ignored worktree path
such as `.bhf-data/podcast-research/queue.sqlite`. It is never committed,
deployed, or opened by reader routes.

Proposed SQLite settings: WAL journal mode, `busy_timeout`, foreign keys on,
single writer transactions, and a schema version table. Tables:

| Table | Purpose |
|---|---|
| `sources` | Cached source registry metadata and revision fingerprint used by a job. |
| `jobs` | One logical unit: source, episode (or batch), stage, status, priority, input fingerprint, attempt counts, worker adapter, configurable batch size, session budget, lease owner and expiry, timestamps. |
| `job_events` | Append-only history: state changes, errors, retries, pauses, resumptions, cancellations, per-episode checkpoints. Indexed by job, episode, stage, and time. |
| `checkpoints` | Atomic per-episode/stage result: payload path or payload JSON hash, engine version, input fingerprint, accepted flag, created timestamp. Unique by `(job_id, episode_id, stage, input_fingerprint)` or an equivalent stable key. |
| `sessions` | Worker session metadata: adapter, optional external session/conversation ID, prompt file hash, started/deadline/ended time, heartbeat, stop reason. No credentials. |
| `proposals` | Inbox proposal file reference, content hash, validation result, rejection reasons, accepted observation IDs, duplicate/idempotency key. |
| `artifacts` | Local cache and transcript normalization artifacts with checksum and provenance. Local only. |
| `errors` | Structured error log with class, message, job, episode, stage, attempt, whether retryable. Optionally mirrored to an ignored JSONL log. |

Job states:

```text
queued -> leased -> running -> checkpointing -> succeeded
                     |             |
                     +--> paused --+--> queued (resume)
                     +--> retry_wait --> queued (retry)
                     +--> failed
                     +--> cancelled
```

A lease has a short heartbeat interval and expiry. A controller that loses its
process leaves a stale lease. On restart, recovery checks the lease, finds the
last valid checkpoint, and returns only incomplete work to `queued`. It never
re-runs completed episodes. `paused` is manual and blocks new leases until
resume. `cancelled` is terminal except through an explicit new job.

### Session work budget and batch sizing

- Default session work budget: **45 minutes**, configurable in the range
  **45-50 minutes**.
- The controller records a session deadline at start and renders it into the
  prompt. The prompt instructs the worker to finish the current episode
  checkpoint, stop starting new episodes after the internal cutoff (for example
  40 minutes), and return. This leaves a safety margin under the reported
  one-hour limit.
- Default batch size: small and configurable, for example 1 episode per prompt
  for long transcripts, or 5-10 for short episodes. The batch size must never be
  larger than what can be checkpointed in one budget window.
- Each episode or stage completion writes one proposal file and one checkpoint.
  A large episode can use sub-stage checkpoints (for example multiple
  observations after a fixed set of transcript chunks) while keeping one
  accepted proposal per episode revision.
- If a session is interrupted, the queue keeps every completed episode and the
  next session receives only the remaining episode IDs. The next prompt is
  self-contained: it includes the source metadata, episode IDs, locator
  conventions, output schema, and the list of completed IDs. It does not depend
  on prior chat history.
- The controller does not auto-start another interactive session unless an
  officially documented non-interactive CLI interface exists and is enabled by
  explicit configuration. The supported default is:

  1. `podcast-research queue next-prompt --job <id>` writes a prompt file under
     the ignored state root.
  2. The operator opens an interactive Freebuff session in the isolated
     worktree and points it at the prompt file and read-only local transcript
     cache.
  3. The worker writes one JSON proposal file per episode atomically into the
     inbox directory (write temporary file, fsync, rename).
  4. The operator runs `podcast-research queue ingest --job <id>` to validate
     and checkpoint proposals.
  5. `podcast-research queue status` shows completed episodes, remaining work,
     errors, and the next prompt command.

  The operator can use `freebuff --continue <conversation-id>` when they choose
  to continue a session. Recovery works without it.

### Model-independent worker adapter interface

The controller defines a small adapter contract. No production AI API is
required. External CLI agents, local models, Freebuff interactive sessions, and
test fakes share it.

```python
class WorkerAdapter:
    adapter_id: str

    def capabilities(self) -> dict:
        """Declare structured_output, headless, session_continue,
        timeout_control, auto_chain, and max_session_minutes."""

    def prepare_session(self, job, prompt_text, workspace) -> "SessionHandle":
        """Write prompt and schema files, record deadline, return handle."""

    def collect_proposals(self, job, inbox_dir) -> list["ProposalEnvelope"]:
        """Read only completed atomic proposal files for assigned episodes."""

    def stop_session(self, handle, reason) -> None:
        """Stop only when supported. Otherwise record manual stop instruction."""

    def health(self) -> dict:
        """Report adapter availability without calling authenticated services."""
```

Adapters planned for later phases:

- `freebuff-interactive`: primary; manual prompt/inbox workflow; continuation
  optional; capability flags honest about missing headless/schema/timeout flags.
- `inbox`: generic file inbox for any external CLI agent or local model.
- `command`: generic subprocess adapter only for tools whose documented
  interface supports non-interactive output. It is disabled unless configured.
- `fake`: deterministic test adapter that emits valid and invalid proposals to
  prove retry, idempotency, and recovery behavior.

The proposal contract is in the
[data contract](podcast-ingestion-data-contract.md). Every proposal includes
`job_id`, `source_id`, `episode_id`, `prompt_sha256`, `input_fingerprint`,
`worker_adapter`, optional `session_id`, optional `model_label`, `schema_version`,
and the structured research fields. The controller rejects missing metadata,
out-of-scope episodes, unnormalized references, fabricated-looking locators,
and duplicate IDs. It does not trust terminal conversation text.

### Isolation and workspace safety

When a worker runs, it uses a separate worktree and an ignored state root. The
prompt forbids edits to tracked files, CKL data, registry files, public
artifacts, and transcripts. The controller takes a Git status snapshot before
and after a session and rejects or quarantines any unexpected tracked change.
No worker credentials are written to the queue, prompts, logs, or repository.

## Research governance and publication safeguards

### Separation from CKL

- CKL remains authoritative. No ingestion stage writes CKL JSON, CKL SQLite,
  CKL curations, CKL manifests, or CKL provenance.
- Podcast observations are a separate research domain with their own review and
  publication states. They cannot claim CKL review status.
- Podcast public projections keep an explicit `source_id`, attribution, official
  source link, locator, AI-assisted disclosure, rights statement, and content
  status.

### Naked Bible preservation

- Existing `nbp-` episode IDs, observation IDs, archive paths, public artifact
  paths, route paths, navigation kinds, labels, research trails, and beta
  disclosures remain stable.
- The Naked Bible compatibility adapter must be lossless for existing fields
  and must produce byte-identical current public artifacts when no new data is
  added. This is a PRI2 acceptance criterion.
- Naked Bible-specific historical tooling and audit snapshots stay retained.
  Generalization adds a new layer around them; it does not delete them.

### Four independent rights decisions

Each source and, where needed, episode records four separate considerations:

1. **Transcript acquisition**: whether obtaining the source text is allowed and
   from which official reference.
2. **Processing permission**: whether the source may be processed for research
   extraction, including AI-assisted processing if required.
3. **Quotation permission**: whether any verbatim excerpt may appear, and any
   length or attribution limits.
4. **Publication authorization**: whether derived observations may be published,
   including offline/PWA availability, and under what attribution.

Each decision has a status, evidence reference, decision date, scope, and notes.
`unknown` is a real state and blocks the corresponding action. A permission
grant for one decision does not imply another. A public download link is not
permission to republish.

### Publication gates

A public podcast artifact is emitted only when:

1. the observation has a human editorial review (`review_status: reviewed`) or
   an explicitly approved beta channel policy that labels it as AI-assisted
   draft research;
2. the source grounding check is confirmed or has a recorded editorial
   disposition;
3. the relevant rights decisions permit the intended public use;
4. the source's publication policy permits the publication channel;
5. the artifact builder validates schema, deterministic rebuild equality,
   disclosure, attribution, official source URLs, and absence of transcript
   bodies or long verbatim excerpts;
6. the source manifest records dataset version, input fingerprints, review
   count, rights status, and generated file hashes.

If any gate fails, the record is withheld with a machine-readable reason.
Publication artifacts are deterministic and rebuild-verified. Adding a new
source does not change existing source output unless its inputs changed.
Git publication is a separate explicit action in the local Research Console
(implemented in PRI8 under `tools/research_console/git_workflow.py`): verified
artifact preview, allowlisted branch staging, commit, feature-branch push, and
draft pull request to `preview` only after separate operator confirmations. It
never merges, never pushes to protected `preview` or `master`, and never
includes private state or transcripts.

### Repository hygiene

Must never be committed:

- full transcripts, normalized transcript text, audio, or media files;
- private proposal files, queue databases, leases, logs, or local caches;
- credentials, tokens, session cookies, or authentication state;
- draft research that has not passed the publication gates.

Tracked content is limited to source registry configuration, schemas, small
synthetic test fixtures, and approved deterministic public artifacts. Synthetic
example data in documentation is clearly labeled and contains no real
transcript text.

## CKP1-CKP5 protection and growth acceptance criteria

The ingestion framework must not add work to reader requests. These prohibitions
are testable:

- No runtime transcript reads, normalization, or parsing.
- No runtime AI or external model requests.
- No outbound network requests from reader routes for podcast research.
- No production database writes from reader routes.
- No per-request rebuild of podcast projections; file-stamp/dataset-versioned
  caches stay bounded.
- No new runtime dependency or second search index for podcast research.
- Public podcast records stay in the existing Unified Research Library catalogue
  path and CKL stays untouched.

Compatibility requirements:

- **Dataset-versioned indexing**: the public catalogue index signature must
  include the source registry revision and every public podcast artifact stamp,
  so one changed source triggers one bounded rebuild and old snapshots are
  replaced, not accumulated.
- **Bounded caching and invalidation**: keep the existing `lru_cache` cap and
  file-stamp approach. Do not add an unbounded per-query or per-observation
  cache.
- **Indexed Scripture retrieval**: podcast observations use normalized
  references in the existing reference span index; no new CKL tables.
- **Research Library filtering and pagination**: source filters use the
  existing filter index and page-window hydration. Deep offsets stay
  independent of full catalogue scans.
- **Offline architecture**: public podcast projections remain static assets or
  deterministic JSON served read-only. No live ingestion in the offline path.
- **Vercel deployment size and publication boundary**: keep pipeline tools,
  transcript caches, and private state out of the deployment through
  `.vercelignore` and explicit `includeFiles`. `includeFiles` uses
  `bhf_web/data/naked_bible_*.json`, `bhf_web/data/podcast_public_sources.json`,
  and only `bhf_web/data/podcast-publication/*/*.{public,manifest}.json`; it does
  not use the broad `bhf_web/data/**` glob. `.vercelignore` and `.dockerignore`
  whitelist only those two publication artifact suffixes under the publication
  directory. `tools/ckp5/vercel_package.py` audits tracked matches and rejects
  publication artifacts whose source is not enabled in the public registry.
  Audit package size before adding each new public source file. Prefer
  deduplicating identical public projections instead of shipping duplicate
  files.

Measurable acceptance targets use the CKP5 isolated podcast growth scenario
with the PRI10A extension: the synthetic Naked Bible collection (610 -> 3,050 ->
6,100 observations) and the generic multi-podcast adapter (610 -> 3,050 ->
6,100 synthetic observations distributed across three temporary sources) are
both loaded while CKL and the study database stay fixed at 1x. The original PRI9
targets are preserved; any unmet target is reported explicitly. Unless noted,
targets are p95 values on the same host and harness as CKP5.

| Metric | 1x (610 obs) | 5x (3,050 obs) | 10x (6,100 obs) |
|---|---:|---:|---:|
| Warm podcast source filter p95 | <= 2 ms | <= 3 ms | <= 5 ms |
| Warm unfiltered Research Library p95 | <= 10 ms | <= 20 ms | <= 50 ms |
| Warm text search p95 | <= 25 ms | <= 50 ms | <= 150 ms |
| Warm reference lookup p95 | <= 2 ms | <= 5 ms | <= 10 ms |
| Cold catalogue initialization | <= 500 ms | <= 1,000 ms | <= 1,500 ms |
| First text index build | <= 200 ms | <= 250 ms | <= 400 ms |
| First reference index build | <= 250 ms | <= 350 ms | <= 500 ms |
| Deep pagination offset difference vs first page | <= 20% | <= 20% | <= 20% |
| Peak RSS, podcast-only isolated scenario | <= 160 MB | <= 220 MB | <= 300 MB |
| Mixed concurrency at 8 workers | zero errors; p95 <= 50 ms; >= 300 rps | zero errors; p95 <= 70 ms; >= 220 rps | zero errors; p95 <= 100 ms; >= 150 rps |
| Local Vercel static staged subtotal | <= 230 MiB | <= 280 MiB | <= 350 MiB (80% of 500 MiB safety ceiling is 400 MiB) |
| Single source public artifact | <= 10 MiB | <= 25 MiB | <= 50 MiB |
| Runtime request forbidden work | 0 transcript reads, 0 AI calls, 0 network calls, 0 DB writes | same | same |

The CKP5 measured reference points are: warm podcast filter 0.318 ms p95 at 10x,
warm text 15.799 ms p95 at 10x, peak RSS 175.66 MB at 10x, zero errors, and
static Vercel subtotal 216.36 MiB at 1x. The targets above preserve margin
against those measurements and the CKP4/CKP5 documented limits. If a target is
missed, the phase does not exit until the cause is fixed or a documented,
reviewed threshold adjustment is accepted before merge. The hosted Vercel
function size still needs authoritative confirmation from build logs; the local
audit is not a hosted measurement.

## PLAISIO Research Console (local-only private application)

Implementation status: the PRI7 console is implemented under
`tools/research_console/` with default bind `127.0.0.1:8790`, and PRI8 adds
Request Guard middleware/security headers, the authorized local Git publication
workflow (`git_workflow.py`, `/git`), honest worker operational states/recovery,
synthetic Freebuff smoke status, backup dry-run/rollback, and deployment
exclusion tests. See the [PRI7 report](podcast-ingestion-pri7-report.md),
[PRI8 report](podcast-ingestion-pri8-report.md), and
[operational runbook](podcast-ingestion-operations-runbook.md) for implemented
pages, startup, screenshots, operations, and limitations. Actual
operator-attended Freebuff smoke execution remains outstanding. PRI9 is
implemented with a read-only public runtime adapter and acceptance evidence;
see the [PRI9 report](podcast-ingestion-pri9-report.md). PRI10 has not started.

### Purpose and stack

The PLAISIO Research Console is a formal deliverable for the ingestion system.
It is a private, local-only web application for managing podcast research
sources, ingestion stages, AI workers, editorial review, rights decisions,
publication artifacts, backups, and explicitly authorized Git actions.

Preferred technology stack, matching PLAISIO:

- Python with FastAPI and Jinja2 templates.
- SQLite for the private console/queue database.
- Lightweight frontend JavaScript and CSS with no heavy build step and no new
  framework dependency.
- Existing PLAISIO visual conventions where practical: the CSS custom
  properties and tokens from `bhf_web/static/styles/theme.css` and related
  styles, restrained cards, clear labels, accessible contrast, keyboard
  navigation, and explicit status badges. The console reuses design tokens and
  visual conventions, not public reader routes or public runtime data.

Implemented local layout (PRI7-PRI8):

```text
# Local-only application (not deployed, not packaged in the wheel/sdist)
tools/research_console/
    app.py               # separate FastAPI app, localhost-only entry point
    service.py           # ConsoleService adapting PRI2-PRI6 services
    security.py          # sessions, CSRF, origin/Host/body/path guards
    git_workflow.py      # authorized local Git publication workflow
    backups.py           # verified private backup/restore with rollback
    templates/           # Jinja2 pages, including git.html and worker.html
    static/              # lightweight JS/CSS using PLAISIO design tokens

# Ignored private local state (never committed, never deployed)
<state-root>/
    queue.sqlite, review.sqlite, console.sqlite
    console/                 # private registry, settings, tokens, smoke status
    prompts/
    checkpoints/
    inbox/
    publication/
    backups/
    logs/                    # metadata-only worker-session.jsonl
    git-worktrees/           # isolated publication worktrees
```

`tools/` is excluded by `.vercelignore`, `.dockerignore`, and setuptools
package discovery. PRI8 packaging/deployment guard tests fail if any console
module, template, static file, state path, database, backup, or transcript is
included in the wheel/sdist configuration, Docker public image inputs, or
Vercel bundle; `vercel.json` `includeFiles` lists no console or state paths and
`excludeFiles` stays `{.bhf-data/**,build/**}`.

### Console architecture

```mermaid
flowchart LR
    Browser["Local browser\nhttp://127.0.0.1:<port>"] -->|loopback HTTP| App["Research Console FastAPI app\nlocalhost-only"]
    App --> Auth["Local session token,\norigin/CSRF checks"]
    App --> Pages["Dashboard, Registry, Queue, Workers,\nPrompts, Editor, Quality, Review,\nRights/Publication, Git, Backup"]
    App --> Core["Shared ingestion services\n(validators, stages, queue)"]
    Core --> DB["Private SQLite\nqueue, checkpoints, review,\naudit, settings"]
    Core --> Files["Ignored state root\nprompts, proposals, artifacts, logs"]
    Core --> Workers["Worker adapters\nFreebuff-first, inbox, future CLI/local"]
    Workers --> External["Operator-attended sessions\nor documented non-interactive commands"]
    App --> Git["Authorized Git workflow\nbranch, commit, draft PR to preview"]
    App --> Backup["Local backup and restore"]
    App -. "validated public artifact only" .-> PublicArtifacts["Tracked public projections"]
    App -. "never imported by" .-x PublicRuntime["Public PLAISIO runtime / Vercel"]
```

### Console pages and capabilities

| Page / module | Capabilities |
|---|---|
| Dashboard | Ingestion statistics by source and stage; episode and observation counts; draft/reviewed/eligible counts; queue counts by state; worker activity; active leases and session budgets; rights blockers; recent errors; backup last success; publication status. |
| Podcast Registry | View sources, series, seasons, episodes, hosts, guests, official URLs, attribution, fingerprints, parser version, and rights summary. Validate and preview registry edits. Editing writes tracked registry files only after explicit save confirmation and diff preview. |
| Episode Discovery | Run dry-run or bounded discovery and metadata verification for a source; inspect discovered candidates, verification sources, transcript availability, failures, and per-episode revision history. |
| Job Queue | Persistent job list by source/stage/episode; per-episode progress and checkpoints; state history; attempts; errors; lease owner and expiry; start, pause, resume, retry, cancel, recover controls with confirmation. |
| Workers | Freebuff-first adapter status and capabilities; manual prompt generation and inbox ingest; session budget configuration (45-50 minutes); worker activity and logs; configurable model adapter registry for Freebuff, future Codex, Claude, and local models. No credential capture. |
| Prompt Templates | Versioned, configurable research prompt templates with variables, schema version, preview, diff, activation, revision history, and hash recorded in proposals. Local overrides are separated from tracked base templates. |
| Observation Editor | Structured fields for every data-contract observation field; speaker and episode provenance; source locator editor; live Scripture reference validation through the shared parser; explicit versus inferred relationship selector; speaker argument versus verified evidence separation; qualifications, competing interpretations, original-language observations, AI disclosure, and status display. Saves create a revision and audit event. |
| Quality and Duplicates | Duplicate and overlap candidates; grounding status coverage; missing locator/speaker/reference checks; evidence-boundary completeness; unsupported or unverified claims; per-source and per-episode quality reports. |
| Editorial Review | Review queue; approve, reject, request changes, revision comparison, reviewer identity and timestamp, decision history, and audit export. Only a human action grants reviewed status. |
| Rights and Publication | Four independent rights decisions per source/episode with evidence reference, date, scope, and notes; publication eligibility checklist; dry-run artifact preview; validated deterministic artifact generation; audit manifest, dataset manifest, hash, and rebuild verification. Fail-closed errors shown with reason codes. |
| Git Workflow | Explicitly authorized creation of a feature branch, commit of allowed tracked files, and draft pull request targeting `preview`. Shows `git status`, diff, file allowlist, commit message, and target branch before authorization. Blocks protected branches, private paths, transcripts, secrets, merge, and production deployment. Uses existing local Git/GitHub authentication; never stores credentials. |
| Backup and Recovery | Create checksummed local backups of queue, checkpoints, review decisions, rights decisions, prompts, proposals, and settings; verify backup; restore with dry-run validation and audit. Transcript cache is excluded by default and can be backed up only as a separate explicit option. No backup is committed or deployed. |
| Model Adapters | Register and configure worker adapters (Freebuff first; optional Codex, Claude, or local model adapters later). Capability flags state headless, structured-output, continuation, timeout, and usage-limit support. Disabled unless configured with an officially supported interface. |

### Console security boundaries

- **Localhost binding by default.** Default host is `127.0.0.1` and the default
  port is separate from the public PLAISIO server (for example `8790`). The
  application refuses non-loopback binding unless an explicit operator flag is
  given with a warning. Do not bind to all interfaces by default.
- **Local session protection.** Generate a random local session token stored
  outside the repository, require it for state-changing requests, set strict
  Secure/SameSite/Origin checks as applicable for loopback, and reject
  cross-origin requests. Add standard response security headers and no-store
  caching.
- **Separate storage.** The console database and state root are separate from
  CKL SQLite, study database, public artifacts, and any public deployment data.
  Default state path is ignored local worktree state (for example
  `.bhf-data/podcast-research/`), never tracked or deployed.
- **No credentials in application storage.** Never store provider API keys,
  Freebuff login tokens, Git credentials, or cookies in the console database,
  templates, logs, or repository. Worker authentication uses the operator's
  existing local CLI/session. Git uses existing local authentication only when
  the operator authorizes an action. Never simulate authentication or bypass
  usage limits.
- **Worker process isolation.** Worker subprocesses start only from explicit
  operator actions. Use bounded process groups, timeouts where the adapter
  supports them, captured logs, and no arbitrary shell command input. The
  console audits tracked file changes after each session. Freebuff is treated
  as an interactive session until an officially documented non-interactive
  interface exists.
- **Filesystem boundaries.** Restrict read/write paths to the configured state
  root, allowed transcript cache, and explicit tracked artifact paths. Reject
  path traversal and symlink escapes. Do not expose arbitrary file download.
- **Git authorization boundary.** Branch creation, commit, push, and draft PR
  creation are separate, explicitly confirmed actions. Only feature branches
  and draft PRs targeting `preview` are allowed. Never push to `preview` or
  `master`, never merge, never trigger production deployment, and never commit
  private state or generated-secret paths. Refuse when `git diff --check` fails
  or disallowed files are staged.
- **Preview versus production.** The console is never included in the public
  Vercel deployment, Docker public runtime, wheel, or sdist. A packaging test
  must prove its absence. Its API routes do not exist in the public FastAPI
  app.
- **Publication separation.** The console can generate and validate a local
  publication artifact, but making it public requires the repository's normal
  review and pull-request process. No direct production write or deployment is
  provided.

### Console operational workflow

1. Operator starts the console locally: `podcast-research console serve`
   (loopback only) and opens it in a local browser.
2. Operator registers or validates a source, runs discovery dry-run, then
   bounded metadata and authorized acquisition stages.
3. Operator creates extraction jobs in the queue. The console generates a
   self-contained prompt for the current batch. Operator starts an interactive
   Freebuff session, or uses another configured adapter.
4. Worker writes atomic JSON proposal files. Operator or console ingests them
   through the validated inbox. Completed episodes checkpoint immediately.
   Interrupted sessions are recovered from leases and checkpoints.
5. Operator reviews quality, duplicates, and grounding reports, edits draft
   observations in the structured editor, and records editorial decisions.
6. Operator records separate rights decisions for acquisition, processing,
   quotation, and publication. Publication page shows eligibility and blockers.
7. Operator generates and verifies deterministic public artifacts locally.
   Deployment follows the normal repository review and release process.
8. Operator creates a backup before risky changes. Operator explicitly
   authorizes branch/commit/draft PR actions for tracked changes only.

### Console measurable acceptance criteria

PRI7 and PRI8 must satisfy these criteria (also listed in the roadmap):

1. Console starts with default host `127.0.0.1`; a non-loopback bind requires
   an explicit flag. Tests prove default binding and rejection of
   cross-origin/state-changing requests without the local session token.
2. Dashboard displays accurate counts from the private SQLite state for at
   least three synthetic sources, 10 jobs across every state, and worker
   sessions. Counts are computed without loading transcripts.
3. Start, pause, resume, retry, and cancel controls change queue state only
   through valid transitions and write an audit event for each action. Tests
   cover every control and invalid transition.
4. Worker orchestration from the console creates a self-contained prompt for
   unfinished episodes only, ingests atomic proposals, recovers an interrupted
   job after lease expiry, and never duplicates completed episodes. The
   Freebuff adapter remains operator-attended and does not claim unsupported
   headless behavior.
5. Prompt templates are versioned with hashes. Activating a new version
   requires explicit confirmation; historical jobs keep their recorded template
   version/hash. Rollback to a prior version is available.
6. Observation editor validation rejects unnormalized Scripture references,
   invalid locators, missing speaker attribution, missing evidence boundary,
   missing AI disclosure, and unverified evidence marked verified. Valid
   edits create immutable revisions and audit events.
7. Quality report identifies duplicate candidates, unconfirmed grounding, and
   missing provenance in the synthetic fixture set. Rights and publication page
   blocks artifact generation when any gate is missing and shows stable reason
   codes.
8. Validated artifact generation produces byte-identical output on repeat and
   fails deterministic verification after an input change. Generated public
   artifact is written only to an explicit output path; draft/private data is
   never written to a public artifact.
9. Authorized Git tests cover branch creation, commit, and draft PR command
   construction with a fake Git/GitHub executable: protected branches, private
   paths, secrets, `git diff --check` failures, merge, and push to `master` or
   `preview` are rejected. No real push occurs in tests. Credentials are never
   stored or logged.
10. Backup and restore round-trip preserves queue, checkpoints, review
    decisions, rights decisions, prompt versions, and proposals with checksum
    verification. Restore requires confirmation and works while the console is
    stopped or uses a safe transaction. Transcript cache is excluded by
    default.
11. Packaging tests prove no console code, template, static file, database,
    state path, or backup appears in the wheel, sdist, Docker public image, or
    Vercel package audit. Public runtime has no import path to the console.

## Proposed CLI commands

The exact executable is a PRI2 decision. A proposed single CLI entry point is
`python tools/podcast_research.py` with subcommands grouped by stage. All
commands accept `--state-dir`, `--source`, `--dry-run`, `--json`, and batch
bounds where relevant. They refuse to write tracked paths unless the publication
step explicitly authorizes it.

```sh
# Registry and validation
python tools/podcast_research.py source validate
python tools/podcast_research.py source list --json
python tools/podcast_research.py source show --source naked-bible-podcast
python tools/podcast_research.py source migrate-naked-bible --dry-run

# Discovery and metadata
python tools/podcast_research.py discover --source <id> --limit 20 --dry-run
python tools/podcast_research.py discover --source <id> --limit 20 --checkpoint
python tools/podcast_research.py verify-metadata --source <id> --limit 20 --retry-failed

# Authorized source acquisition and normalization
python tools/podcast_research.py acquire --source <id> --limit 5 --dry-run
python tools/podcast_research.py normalize --source <id> --limit 5 --checkpoint
python tools/podcast_research.py cache status --source <id>

# Queue and worker sessions
python tools/podcast_research.py queue init
python tools/podcast_research.py queue enqueue --stage research-extraction --source <id> --episode <episode-id>
python tools/podcast_research.py queue next-prompt --job <job-id> --budget-minutes 45
python tools/podcast_research.py queue ingest --job <job-id> --inbox <inbox-dir>
python tools/podcast_research.py queue status --json
python tools/podcast_research.py queue pause --job <job-id>
python tools/podcast_research.py queue resume --job <job-id>
python tools/podcast_research.py queue retry --job <job-id>
python tools/podcast_research.py queue cancel --job <job-id>
python tools/podcast_research.py queue recover --dry-run
python tools/podcast_research.py queue history --episode <episode-id> --json

# Research validation and review
python tools/podcast_research.py validate-proposals --job <job-id>
python tools/podcast_research.py validate-scripture --source <id>
python tools/podcast_research.py classify --source <id> --limit 50
python tools/podcast_research.py detect-duplicates --source <id> --limit 50
python tools/podcast_research.py verify-grounding --source <id> --limit 25
python tools/podcast_research.py review queue --source <id> --limit 20
python tools/podcast_research.py review decide --observation <id> --status reviewed --reviewer <name>

# Publication and runtime artifacts
python tools/podcast_research.py export-public --source <id> --dry-run
python tools/podcast_research.py export-public --source <id> --output <path> --audit-output <path>
python tools/podcast_research.py verify-public --source <id>
python tools/podcast_research.py manifest --source <id>

# Local-only Research Console (proposed for PRI7; never deployed)
python tools/podcast_research.py console serve --host 127.0.0.1 --port 8790
python tools/podcast_research.py console backup --output <ignored-backup-path>
python tools/podcast_research.py console restore --input <ignored-backup-path> --dry-run
```

All commands are proposed for later phases; none are implemented in PRI1.

## Migration strategy

1. **Freeze and protect the Naked Bible baseline.** Record current public
   artifact hashes and behavior tests. Do not edit archive observations or
   public beta data in PRI2. Keep the future Research Console out of the public
   runtime and deployment from the start.
2. **Add the universal registry and schemas beside existing code.** Keep
   `framework/research/naked_bible/archive.json` as the Naked Bible master
   record. Add a compatibility adapter that reads it and maps fields into the
   universal model without mutating it.
3. **Move shared validation and orchestration into reusable modules.** Keep old
   CLI commands as thin wrappers so existing documented commands and tests keep
   working.
4. **Add new sources in dry-run and draft-only mode.** Registry entries and
   source adapters first produce local draft records only. No public artifact is
   changed.
5. **Add generic runtime adapters behind explicit source configuration.**
   Naked Bible routes and projection shapes stay unchanged. New sources expose
   their public records through the existing Research Library source adapter
   pattern and only after publication gates pass.
6. **Add packaging and doc updates only with the first approved public source
   artifact.** Keep `.vercelignore` and `includeFiles` aligned. Validate package
   size and offline behavior before merge.
7. **Rollback is artifact-based.** A source can be removed from the runtime
   source list or publication manifest without touching CKL or Naked Bible
   data. Public artifacts are deterministic and can be regenerated from the
   reviewed archive and registry.

## Open decisions for PRI2 or later

- Exact tracked paths for the universal registry and schemas.
- Whether the SQLite queue module lives in `tools/podcast_research/` or a
  package under `framework/research/`. It must not ship to Vercel runtime.
- Final local module path, default port, and session-token storage location for
  the Research Console. Proposed default is `tools/research_console/` on
  loopback port `8790`.
- How the release process adds new public artifact files to Vercel packaging
  and `MANIFEST.in` without broadening the bundle.
- Whether a future Freebuff release documents a non-interactive structured
  output interface. Re-check the CLI help and official docs before enabling any
  automatic chaining.
- Rights decisions for Forgotten Jesus and BEMA Discipleship. PRI10 cannot
  publish transcript-derived observations for either source until those
  decisions are recorded and reviewed.
- Final console UI pages, local session protection details, and authorized Git
  action wording are refined in PRI7-PRI8 with owner review.

## Related documentation

- [Narrative Explorer and PLAISIO research](narrative-explorer/README.md)
- [Evidence and connection contract](narrative-explorer/03-evidence-and-connection-contract.md)
- [Naked Bible research rights and retrieval](naked-bible-research-rights-and-retrieval.md)
- [CKP1](ckl-performance-ckp1-report.md),
  [CKP2](ckl-performance-ckp2-report.md),
  [CKP3](ckl-performance-ckp3-report.md),
  [CKP4](ckl-performance-ckp4-report.md),
  [CKP5](ckl-performance-ckp5-report.md) performance reports
- [Data retention](bhf-data-retention.md)
- [Release management](release-management.md)
