# PLAISIO podcast research ingestion roadmap

Status: PRI1 roadmap with implementation status for PRI2–PRI10B. PRI10 podcast
onboarding remains unstarted. PR #143 (`Podcast Research Ingestion Framework
and Research Studio`) is ready for review against `preview`.

The roadmap has ten phases (PRI1-PRI10). A phase cannot be skipped. Worker
orchestration (PRI4) comes before research extraction (PRI5). The private,
local-only PLAISIO Research Console (PRI7-PRI8) comes before the Forgotten
Jesus and BEMA Discipleship pilots (PRI10).

Each phase has an entry condition, deliverables, and measurable exit criteria.
A phase cannot weaken existing CI gates, CKL integrity checks, or Naked Bible
regression coverage. Every phase keeps these invariants:

- CKL stays authoritative and untouched by podcast ingestion.
- Existing Naked Bible identifiers, archive data, observations, trails,
  disclosures, routes, public artifacts, and tests stay compatible.
- Transcript acquisition, processing, quotation, and publication authorization
  stay independent decisions.
- No transcript, audio, private proposal, queue database, credential, backup, or
  local cache is committed or deployed.
- No runtime reader request reads transcripts, calls AI services, makes an
  outbound podcast research request, or writes a production database.
- CKP1-CKP5 performance and Vercel packaging limits stay protected.
- The framework stays model-independent and does not require a paid AI API.
- The Research Console binds to localhost by default, uses separate private
  storage, and is never included in the public Vercel deployment or public
  runtime.

## Phase overview

| Phase | Focus | Public data change? | Production behavior change? |
|---|---|---|---|
| PRI1 | Audit, architecture, data contract, roadmap, report | No | No |
| PRI2 | Universal source registry, schemas, validator, Naked Bible compatibility adapter | No | No |
| PRI3 | Resumable discovery, metadata verification, authorized acquisition, transcript normalization | No | No |
| PRI4 | Persistent SQLite queue, Freebuff-first worker orchestration, versioned prompt templates, checkpoint recovery | No | No |
| PRI5 | Model-independent research extraction, proposal validation, Scripture validation, classification, duplicates, source grounding | No | No |
| PRI6 | Editorial review, rights verification, publication artifact backend contracts and deterministic generation | No | No |
| PRI7 | PLAISIO Research Console: core local-only application for ingestion, workers, review, rights, publication, and backups | No direct change; produces validated local artifacts only | No |
| PRI8 | Research Console security boundaries, authorized Git workflow, adapter expansion, backup/recovery and packaging exclusion acceptance | No | No |
| PRI9 | Source-independent public runtime adapters, publication deployment, CKP1-CKP5 protection, scale and packaging acceptance | Only after gates pass and review | Only behind explicit source configuration |
| PRI10 | Onboard Forgotten Jesus and BEMA Discipleship with bounded pilots using the completed Console and pipeline | Only after per-source rights and review decisions | Only after explicit source enablement |
| PRI10B | Research Studio guided UX redesign around Dashboard, Podcasts, Research, Review, Publish, and Settings while preserving PRI1–PRI10A behavior and safeguards | No | No |

## PRI1 - Audit and architecture

Status: complete when the four PRI1 documents are reviewed and accepted through
the draft PR to `preview`. The PR remains draft until owners approve merge; a
draft PR is never merged as part of phase completion.

Deliverables:

- `docs/podcast-ingestion-architecture.md`
- `docs/podcast-ingestion-data-contract.md`
- `docs/podcast-ingestion-roadmap.md`
- `docs/podcast-ingestion-pri1-report.md`
- Reusable component audit, hardcoded assumption audit, gaps, diagrams,
  proposed commands, synthetic schema examples, migration strategy, publication
  safeguards, Freebuff CLI investigation, Research Console architecture and
  security boundaries, and measurable later-phase acceptance criteria.

Exit criteria:

- [x] Naked Bible implementation, services, projections, editorial/publication
      workflows, rights documentation, and CKP1-CKP5 reports inspected.
- [x] Universal source registry and universal observation schema designed with
      synthetic examples only.
- [x] Resumable stage design and model-independent worker design documented.
- [x] Freebuff CLI documented capabilities and limits investigated.
- [x] PLAISIO Research Console design documented with localhost default,
      separate storage, security boundaries, UI, workflow, Git authorization,
      backup/recovery, and acceptance criteria.
- [x] Existing regression and integrity checks run; results recorded.
- [x] `git diff --check` passes.
- [x] No transcripts acquired, no research ingested, no scholarly content
      changed, no CI changed, no console implemented, no merge or promotion.

## PRI2 - Universal source registry, schemas, and Naked Bible compatibility adapter

Status: implemented for review on the existing draft PR to `preview`. The PR
stays draft; no public artifact, production behavior, or CI gate changed.
Acceptance still requires owner review.

Entry condition: PRI1 architecture and data contract accepted. Rights status for
new sources remains out of scope.

Deliverables:

- Universal source registry file and JSON schemas for source, episode,
  proposal, observation, locator, rights decision, and public artifact.
- Source registry validator and observation/proposal validator library with
  structured errors.
- Naked Bible compatibility adapter that reads the existing archive and maps it
  into the universal model without altering stored Naked Bible data.
- Small synthetic fixtures under `tests/fixtures/podcast_research/`.
- Documentation for registry authoring and validator error codes.
- Narrow documentation index update if new docs are added.

Acceptance criteria:

1. Registry validator accepts valid synthetic entries for at least three
   sources and rejects each of: duplicate `source_id`, non-official host URL,
   invalid date, non-positive duration, missing series reference, invalid
   rights enum, `granted` without evidence/date, stale fingerprint. All negative
   cases have explicit tests.
2. Observation validator rejects each of: unknown episode, unknown source,
   unnormalized Scripture reference, reference appearing in both primary and
   related arrays, explicit relationship with inferred-only type, inferred
   relationship labeled explicit, missing locator, timestamp beyond episode
   duration, invalid page number, fabricated speaker (not in registry or
   transcript-checked), unverified evidence presented as verified, AI-assisted
   record without disclosure, reviewed record without reviewer, eligible record
   without review, and public record with unknown publication rights.
3. Validator accepts a synthetic case for each allowed locator type (`page`,
   `timestamp`, `chunk`, `paragraph`) and rejects malformed forms.
4. Naked Bible compatibility round-trip test proves that mapping the current
   archive into universal objects and back preserves every existing field value
   and that the current `naked_bible_public.json`, `naked_bible_public_beta.json`,
   and `naked_bible_community_beta.json` files are byte-identical. New public
   artifact generation is not required in PRI2; this criterion uses a test-only
   projection check or adapter equivalence fixture.
5. Existing Naked Bible commands (`validate`, `report`, `export-public`) and
   artifact validation produce the same outputs and exit codes as before.
6. No production runtime import of new ingestion modules; no change to
   `vercel.json`, `includeFiles`, `MANIFEST.in`, or deployed artifact bytes.
7. `python tools/validate.py framework/` passes. Targeted tests pass:
   Naked Bible research, public beta, editorial preview, public projection,
   reconciliation, consolidation, verification, batch runner, unified research,
   research trails, and research category coverage. `git diff --check` passes.
8. Existing CKL and Naked Bible integrity commands run unchanged; any skipped
   deterministic transcript rebuild is reported with its existing skip reason.

## PRI3 - Resumable discovery, metadata, authorized acquisition, and normalization

Status: implemented for review on the existing draft PR to `preview`. The PR
stays draft. No public artifact, production behavior, CKL data, or CI gate
changed. Acceptance still requires owner review.

Entry condition: PRI2 registry and validator accepted. Authorization rules are
documented. No source processing occurs without a recorded decision.

Deliverables:

- Independently executable stages 1-4: discovery, metadata verification,
  authorized source acquisition, transcript normalization.
- Generic source adapter contract and an RSS/HTML adapter usable with synthetic
  fixtures. Naked Bible adapter keeps current behavior and paths.
- Local cache manifest with origin URL, retrieval time, checksum, and rights
  decision reference.
- Normalized transcript representation with stable page, paragraph, chunk, and
  optional timestamp anchors. No normalized transcript tracked.
- Dry-run, bounded batch, retry, checkpoint, incremental update, and recovery
  behavior with tests.
- Isolated state root conventions and worktree/port/runtime database guidance.

Acceptance criteria:

1. Dry run performs zero writes to tracked files, cache, queue, or checkpoints,
   proven by filesystem snapshot tests.
2. Interrupt recovery: kill a batch process after N episodes and restart. The
   completed N checkpoints remain valid, no episode is reprocessed, and no
   duplicate episode/checkpoint row exists. Test covers interruption after a
   successful checkpoint, during a write, and during a failed fetch.
3. Retry tests cover transient failure, permanent HTTP failure, parse failure,
   and authentication/usage-limit class. Auth/limit errors stop retries and
   produce a paused state, not a retry loop.
4. Incremental update: unchanged metadata and transcript hash skip downstream
   work (0 stage executions); one changed source fingerprint creates exactly one
   new revision while retaining the previous checkpoint/history.
5. Authorization gate: acquisition for a source with `acquisition.status` not
   `granted` makes zero network requests and records a machine-readable
   blocked reason. All four rights decisions remain independent in tests.
6. Transcript normalization is deterministic for the same input bytes and
   parser version (same hashes across repeated runs). Page locators survive PDF
   form-feed input; timestamp locators survive the synthetic timed fixture.
7. No transcript, audio, normalized text, or cache file appears in
   `git status`; `.gitignore`/state root tests reject tracking these extensions
   or paths. No state file is included in the Vercel bundle audit.
8. Existing Naked Bible behavior remains unchanged and targeted regressions
   pass. `git diff --check` passes.

## PRI4 - Persistent queue, Freebuff-first worker orchestration, and versioned prompt templates

Entry condition: PRI3 stage checkpoints and source normalization accepted.
Freebuff CLI capability declarations are documented and the operator workflow is
approved.

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). See the [PRI4 report](podcast-ingestion-pri4-report.md).

This phase builds orchestration only. It does not add the AI research
extraction stage; that is PRI5.

Deliverables:

- Local SQLite job queue under ignored state root with schema versioning,
  WAL/busy timeout, transactions, and append-only event history.
- Commands/API for enqueue, next prompt, ingest, status, pause, resume, retry,
  cancel, recover, and history.
- Configurable batch size and 45-50 minute session work budget (default 45).
- Atomic checkpoints after each completed episode or research stage.
- Automatic stale-lease detection and safe recovery.
- Idempotent processing and duplicate prevention.
- Per-episode processing history and structured error logs.
- Versioned, configurable research prompt templates with variables, schema
  version, hash, activation, diff, and rollback.
- Worker adapter interface and adapters: `freebuff-interactive`, generic `inbox`,
  optional `command` only for documented non-interactive interfaces, and `fake`.
- Structured JSON proposal envelope validation and quarantine (no extraction
  generation yet).
- Self-contained prompt generator that does not rely on previous conversation
  history.
- Manual resume workflow documented. Automatic chaining remains disabled unless
  an officially documented Freebuff capability is configured.

Acceptance criteria:

1. Queue state tests cover every transition and reject invalid transitions.
   `paused`, `cancelled`, and terminal states behave as specified.
2. Crash recovery: simulate a killed worker with a live lease; after lease
   expiry `queue recover` leaves valid proposal/checkpoints accepted, returns
   incomplete work to `queued`, increments attempts, and writes an event for
   each episode. Re-running recovery is idempotent (no duplicate events or jobs).
3. Idempotency: ingesting the same proposal file twice produces one accepted
   checkpoint and one queue event. Two proposals with the same episode and
   input fingerprint but different file names resolve to one accepted revision;
   conflicts are quarantined with an error, not silently merged.
4. Duplicate prevention: retry after partial success never creates duplicate
   job rows, checkpoint rows, or proposal references. Duplicate observation IDs
   inside one proposal are rejected.
5. Session budget: default budget is 45 minutes; configuration accepts only
   45-50 minutes for Freebuff. Test verifies the deadline is recorded and the
   prompt cuts off new episode starts at the internal cutoff. The controller
   does not claim to enforce a CLI timeout that Freebuff does not document.
6. Failure handling: transport failure, malformed JSON, wrong episode ID,
   out-of-scope observation, schema violation, and timeout/unknown interruption
   each produce structured errors and bounded retries or quarantine. A reported
   usage/auth limit stops that session and marks it resumable; no code retries
   around a usage limit.
7. Manual resume: generate a prompt for a job with half the episodes complete.
   The prompt lists only unfinished episode IDs, includes schema/locator rules,
   and does not contain prior conversation history. Starting with a new empty
   worker session completes the job. Test proves completion with a fake worker
   and no use of `--continue`.
8. Freebuff adapter capability test asserts that headless/structured-output/
   timeout flags are not assumed when the documented CLI does not expose them.
   Prompt/inbox mode works with an operator-driven workflow and rejects
   unexpected tracked file changes.
9. Prompt template tests: two template versions have distinct hashes; activation
   and rollback are explicit and audited; an existing job keeps its recorded
   template version/hash after a new template is activated; template rendering
   is deterministic and includes no credentials or prior conversation history.
10. Per-episode history query returns ordered events for a test episode and
    error logs contain no credentials or transcript bodies.
11. Targeted Python and frontend tests that touch research services still pass;
    no runtime service imports queue or worker code. `git diff --check` passes.

## PRI5 - Model-independent research extraction and validation

Status: implemented for review on the existing draft PR to `preview` with
synthetic fixtures only; see the
[PRI5 report](podcast-ingestion-pri5-report.md). The PR remains draft.

Entry condition: PRI4 worker orchestration, prompt templates, and proposal
inbox accepted. Worker orchestration is already tested before extraction starts.

Deliverables:

- Stage 5 AI-assisted research extraction using the PRI4 queue, templates, and
  worker adapters. Structured proposals from Freebuff, external CLI agents, and
  local models use the same contract. No production AI API required.
- Stages 6-9: Scripture reference validation, research classification,
  duplicate detection, source-grounding verification.
- Timestamp, page, chunk, and paragraph locator grounding.
- Speaker verification against source metadata and normalized transcript.
- Explicit versus inferred relationship validation.
- Duplicate and near-duplicate detection within a source and across sources,
  with human disposition for overlaps.
- Structured verification reports that never grant human review.
- Synthetic and existing local Naked Bible fixture regression tests.

Acceptance criteria:

1. Extraction through the fake worker and at least one non-Freebuff adapter
   path produces the same validated observation structure for the same
   synthetic transcript. A worker's terminal conversation text is never used as
   the acceptance source; only validated proposal files are accepted.
2. Proposal validation rejects missing `prompt_sha256`, input fingerprint,
   worker/session metadata, assigned episode mismatch, duplicate observation
   IDs, out-of-scope observations, unnormalized references, and missing
   locators. Valid synthetic proposals pass.
3. Scripture validation rejects invalid book names, malformed ranges, duplicate
   references, reference in both primary/related, and wrong relationship basis.
   It accepts all canonical forms produced by the repository Scripture parser,
   including cross-chapter ranges and book aliases.
4. Grounding tests cover: locator resolves, locator out of range, speaker
   confirmed, speaker unconfirmed, claim term coverage below threshold,
   relationship term not found, timestamp present, page present, missing page.
   Each produces the specified automated status and never `reviewed`.
5. Grounding is deterministic for the same normalized source and observation
   revision. Re-running unchanged input produces no state change.
6. Classification output uses the shared subject IDs and evidence
   classifications. Unknown classifications produce validation errors, not
   guessed subjects.
7. Duplicate detection catches exact ID duplicates, same content hash, and
   near-duplicate test pairs; rejected duplicates stay in history with reason.
   It never auto-deletes prior observations.
8. An unanchored record (withheld no-supported-passage case) stays a draft with
   no invented reference, matching existing Naked Bible behavior.
9. Naked Bible verification fixture results are preserved; existing
   `naked_bible_verification.py` tests pass unchanged. No transcript content is
   required in CI for deterministic fixtures; tests use small synthetic text.
10. Extraction and validation stages never mark a record reviewed or
    publication eligible. No public artifact changes. `git diff --check` passes.

## PRI6 - Editorial review, rights verification, and publication artifact backend

Status: implemented for review on the existing draft PR to `preview` with
synthetic fixtures only; see the
[PRI6 report](podcast-ingestion-pri6-report.md). The PR remains draft.

Entry condition: PRI5 extraction, grounding, and duplicate results accepted.
Rights decision model is implemented and source publication policy is documented.

Deliverables:

- Stage 10 editorial review backend: review queue, decisions with reviewer
  identity, disposition, revision comparison, history, and audit export.
- Rights verification backend for four independent decisions with evidence
  reference, date, scope, and notes.
- Stage 11 deterministic publication artifact builder with per-source audit
  manifest, dataset manifest, disclosure templates, rights gate, deterministic
  rebuild verification, and verbatim overlap detection.
- CLI/server contracts that the Research Console will use in PRI7-PRI8.
- Publication safeguards enforcement and rollback procedure.

Acceptance criteria:

1. Only a human reviewer can set `reviewed` or `eligible`. Automated stages
   attempting those states fail validation tests. Reviewed records require
   reviewer identity and timestamp.
2. Publication gate matrix tests reject each missing condition: unreviewed,
   invalid grounding without disposition, unknown/denied publication rights,
   denied/unknown processing for transcript-derived content, quotation excerpt
   without quotation permission, missing attribution, missing official source
   URL, missing AI disclosure, verbatim overlap over threshold, draft-only
   source policy. Every rejection has a stable reason code.
3. Deterministic rebuild: generating each public artifact twice produces
   identical bytes and hashes. `verify-public` fails when any input, review,
   rights decision, or review label changes without regeneration.
4. Rights independence tests prove acquisition, processing, quotation, and
   publication decisions do not imply one another. `unknown` blocks the
   corresponding action and `not_applicable` requires a recorded reason.
5. A general-research or unanchored draft stays withheld and cannot enter a
   public artifact without the explicit supported process.
6. No transcript, audio, proposal, queue, or local path appears in any tracked
   artifact. Draft/private data is never written to a public artifact.
7. Existing Naked Bible public artifacts and workflows remain byte-identical
   and unchanged; existing Naked Bible publication tests pass.
8. `git diff --check` passes.

## PRI7 - PLAISIO Research Console core local-only application

Status: implemented for review on the existing draft PR to `preview` with
synthetic fixtures only; see the
[PRI7 report](podcast-ingestion-pri7-report.md). The PR remains draft. The
console is private and local-only under `tools/research_console/`; no real
transcripts or research were ingested or published, and PRI8 has not started.

Entry condition: PRI6 editorial, rights, and publication backend accepted.
Console UI and API design is approved.

Deliverables:

- Private local-only FastAPI and SQLite web application under proposed
  `tools/research_console/` using Jinja2 templates and lightweight frontend
  JavaScript/CSS. Reuse PLAISIO visual design tokens and conventions where
  practical. No new heavy frontend build step.
- Local start command bound to `127.0.0.1` by default on a port separate from
  the public PLAISIO server (proposed `8790`).
- Dashboard with ingestion statistics and worker activity.
- Podcast registry and episode discovery pages.
- Persistent job queue page with per-episode progress and start, pause, resume,
  retry, and cancel controls.
- Freebuff-first worker orchestration page with checkpoint recovery and manual
  prompt/inbox workflow.
- Versioned and configurable prompt template management.
- Structured research observation editor with source provenance and live
  Scripture reference validation.
- Duplicate detection and research quality reporting pages.
- Editorial approval, rejection, and revision workflow pages.
- Publication eligibility and rights verification page.
- Validated publication artifact generation page with dry-run, preview, audit
  manifest, and deterministic hash verification.
- Configurable model adapter registry for Freebuff and future Codex, Claude, and
  local model support. Capability flags display what each adapter supports.
- Local backup and recovery of research progress.

Acceptance criteria:

1. Console starts with default host `127.0.0.1`; a non-loopback bind requires
   an explicit flag. Tests prove default binding and rejection of loopback
   requests without the local session token for state-changing actions.
2. Dashboard displays accurate counts from private SQLite state for at least
   three synthetic sources, 10 jobs across every queue state, and active worker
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
   missing AI disclosure, and unverified evidence marked verified. Valid edits
   create immutable revisions and audit events. Provenance panel links to
   episode, source locator, and proposal hash.
7. Quality report identifies duplicate candidates, unconfirmed grounding, and
   missing provenance in the synthetic fixture set. Rights and publication page
   blocks artifact generation when any gate is missing and shows stable reason
   codes.
8. Validated artifact generation produces byte-identical output on repeat and
   fails deterministic verification after an input change. Generated public
   artifact is written only to an explicit output path; draft/private data is
   never written to a public artifact.
9. Model adapter page lists Freebuff as primary and declares capability flags
   for future Codex, Claude, and local adapters. Unsaved/unsupported adapter
   configuration cannot start jobs. No credentials are accepted or stored.
10. Backup and restore round-trip preserves queue, checkpoints, review
    decisions, rights decisions, prompt versions, and proposals with checksum
    verification. Restore requires confirmation and works while the console is
    stopped or uses a safe transaction. Transcript cache is excluded by
    default.
11. Local storage is separate from CKL SQLite, study database, and public
    artifacts. No public runtime route imports the console. `git diff --check`
    passes.

## PRI8 - Research Console security, authorized Git workflow, and deployment exclusion

Status: implemented for review on the existing draft PR to `preview` with
synthetic fixtures and fake Git/GitHub executables only; see the
[PRI8 report](podcast-ingestion-pri8-report.md) and the
[operational runbook](podcast-ingestion-operations-runbook.md). The PR remains
draft. No real podcast material or research was ingested or published, no real
GitHub publication action was performed, actual operator-attended Freebuff
synthetic smoke execution remains outstanding. PRI9 is implemented for review;
see the [PRI9 report](podcast-ingestion-pri9-report.md). PRI10 has not started.

Entry condition: PRI7 console core accepted. Operator workflow and security
review are approved.

Deliverables:

- Hardened localhost-only server configuration, local session token, origin
  and CSRF checks, security headers, `no-store` caching, and filesystem/path
  restrictions.
- Explicitly authorized GitHub branch, commit, and draft pull request creation
  with preview diff, file allowlist, protected-branch blocks, and audit log.
  Uses existing local Git/GitHub authentication only; never merges, never pushes
  to protected branches, never deploys production.
- Operational hardening for widowed worker processes, bounded process groups,
  worker session logs, and unexpected tracked-file-change detection.
- Packaging exclusion tests and deployment boundary checks.
- Expanded backup/recovery acceptance and operational runbook for start, stop,
  restore, and recovery.
- Documentation of supported and unsupported adapter capabilities, including
  future Codex, Claude, and local model adapters.

Acceptance criteria:

1. Security tests reject cross-origin requests, missing/invalid local session
   token, path traversal, symlink escape, oversized request bodies, and
   arbitrary shell command input. Response headers include the standard security
   headers used by PLAISIO while keeping local session behavior workable.
2. Authorized Git tests cover branch creation, commit, and draft PR command
   construction with a fake Git/GitHub executable: protected branches, private
   paths, transcripts, secrets, `git diff --check` failures, merge, and push to
   `master` or `preview` are rejected. No real push occurs in tests. Credentials
   are never stored or logged.
3. Operator authorization is required for each action group (branch, commit,
   push/draft PR). The console refuses to stage disallowed files and shows the
   exact branch, files, commit message, and draft PR target (`preview`) before
   confirmation.
4. Backup and restore tests preserve state after simulated interruption and
   reject corrupted backup checksums. Restore dry-run makes no writes. Backups
   never appear in tracked files or deployment packages.
5. Packaging tests prove no console code, template, static file, database,
   state path, backup, or transcript appears in the wheel, sdist, Docker public
   image, or Vercel package audit. `vercel.json` `includeFiles` and
   `.vercelignore` explicitly exclude console and private state. Public runtime
   has no import path to the console.
6. Console does not start or enable unsupported automatic Freebuff chaining.
   Provider usage/auth limits stop sessions and leave resumable state without
   bypassing limits.
7. Operational runbook tested: console stop/restart during an active job
   recovers from queue checkpoints with no lost completed episodes and no
   duplicate accepted proposals.
8. Full targeted test set passes and `git diff --check` passes. No CI gate is
   weakened.

## PRI9 - Source-independent runtime adapters, CKP protection, scale, and packaging acceptance

Status: implemented for review on the existing draft PR to `preview` with
synthetic sources only; see the [PRI9 report](podcast-ingestion-pri9-report.md).
No new production source was enabled, no synthetic research was published to
the live application, and the PR remains draft. Production Docker and hosted
Vercel size confirmation remain blocked in the local environment as documented
in the report. PRI10 has not started.

Entry condition: PRI8 console accepted. No new source is publicly enabled
unless its publication gates are approved.

Deliverables:

- Source registry-driven projection loader, generic podcast runtime source
  adapter, and compatibility wrappers for Naked Bible.
- Generalization of Narrative Explorer, Unified Research Library, Research
  Trails, editorial preview, and frontend source labels without changing
  Naked Bible output.
- Multi-source synthetic scale harness extending `tools/ckp5/podcast_scale.py`
  and `tools/ckp5/vercel_package.py` patterns. No synthetic records committed.
- 1x/5x/10x benchmarks for single-source and multi-source growth.
- Runtime prohibition tests for transcript reads, AI calls, outbound network,
  and production database writes during reader requests.
- Offline/PWA check for public podcast projections.
- Vercel package budget check and hosted-size documentation.
- Cache invalidation tests for changed source registry, changed public
  artifact, added source, removed source, concurrent first access, and stale
  snapshots.

Acceptance criteria:

1. Naked Bible preservation: current public projections remain byte-identical
   after adapter generalization; existing Naked Bible route responses, research
   trail shapes, disclosures, navigation targets, and tests remain unchanged.
2. New source runtime adapter is disabled by default and appears only after its
   registry and publication artifact are explicitly enabled. Disabling a source
   removes it from runtime output without touching other sources or CKL.
3. Research Library source filter, pagination, facets, source-local failure
   behavior, and Narrative Explorer projection include generic source records
   without duplicate index paths. Existing 713-query and route/adapter
   equivalence snapshots remain exact for existing sources.
4. All growth targets in the architecture document pass at 1x, 5x, and 10x:
   - warm podcast source filter p95 <= 2 / 3 / 5 ms;
   - warm unfiltered Research Library p95 <= 10 / 20 / 50 ms;
   - warm text search p95 <= 25 / 50 / 150 ms;
   - warm reference lookup p95 <= 2 / 5 / 10 ms;
   - cold catalogue initialization <= 500 ms / 1.0 s / 1.5 s;
   - first text index build <= 200 / 250 / 400 ms;
   - first reference index build <= 250 / 350 / 500 ms;
   - deep pagination offset difference <= 20%;
   - podcast-only peak RSS <= 160 / 220 / 300 MB;
   - mixed 8-worker concurrency zero errors, p95 <= 50 / 70 / 100 ms,
     throughput >= 300 / 220 / 150 rps.
5. CKP2/CKP3/CKP4/CKP5 existing tests and equivalence snapshots pass without
   weakening. CKL SQLite storage and CKL verification metrics do not regress
   beyond documented baselines.
6. Prohibition tests assert zero transcript reads, zero AI/external model
   requests, zero outbound network calls, and zero database writes during
   Narrative Explorer and Research Library reader requests.
7. Dataset-versioned index invalidation: changing one source artifact rebuilds
   the catalogue once and drops the old snapshot reference; no unbounded cache
   growth across repeated source changes. Concurrent first access builds one
   index.
8. Vercel local static staged subtotal <= 230 / 280 / 350 MiB at 1x/5x/10x and
   single-source public artifacts <= 10 / 25 / 50 MiB. No ingestion tool,
   console, state, transcript, or test file is included in the deployment
   bundle. Hosted Vercel bundle confirmation is recorded from authorized build
   logs when available; if unavailable, it stays explicitly documented as
   blocked.
9. Offline/PWA test confirms public podcast projections are available offline
   without live ingestion and without exposing drafts or private state.
10. Fresh production Docker acceptance and browser regression suites required
    by repository policy pass without skipped mandatory cases.
    `git diff --check` passes.

## PRI10 - Onboard Forgotten Jesus and BEMA Discipleship

Entry condition: PRI2-PRI9 accepted. The Research Console and pipeline are
available. Each source has a recorded rights review covering acquisition,
processing, quotation, and publication. No source is onboarded by bypassing a
missing decision.

Pilot-readiness carry-forward requirements from PRI3 (resolved by PRI10A):

- **Raw PDF binary extraction:** resolved in PRI10A. `framework/research/podcasts/pdf_transcript.py`
  (`pdf-transcript/1.0`) extracts deterministic page text from authorized raw
  PDF bytes and preserves page locators and blank-page counts. Malformed,
  truncated, encrypted, or unsupported PDFs fail closed, and interrupted
  extraction leaves no partial normalization checkpoint. Metadata-only pilot
  plans in [podcast-ingestion-pri10a-pilot-plans.md](podcast-ingestion-pri10a-pilot-plans.md)
  keep real source acquisition blocked until owner authorization.
- **Same-URL transcript refresh:** resolved in PRI10A. `run_refresh` and the CLI
  `refresh` stage revalidate cached blob checksums, make zero writes for
  unchanged bytes, and create new acquisition/normalization revisions for
  changed bytes while preserving earlier revisions and the source registry
  revision. Tests cover unchanged refresh, changed refresh history, corrupt
  cache detection, dry-run, bounds, and authorization gating.
- **PRI10A status:** implementation and pilot-readiness verification are
  complete, but PRI10 onboarding is not started. Forgotten Jesus and BEMA
  Discipleship remain metadata-only plans; no registry entry, source enablement,
  or real transcript processing occurs before recorded rights decisions and
  owner approval. See [podcast-ingestion-pri10a-report.md](podcast-ingestion-pri10a-report.md).

Deliverables:

- Registry entries for Forgotten Jesus and BEMA Discipleship with verified
  podcast, host, publisher, website, RSS, season/episode, attribution, and
  rights fields. Unknown fields stay null or `unknown`.
- Source-specific discovery adapters only where generic RSS/HTML discovery is
  insufficient.
- Bounded draft-only ingestion pilots managed through the Research Console with
  per-episode checkpoints, history, and error logs.
- Editorial review queues and publication decisions for each source in the
  console.
- Publication artifacts and runtime source enablement only where rights and
  review gates permit.

Acceptance criteria:

1. Each source passes registry validation with no inferred speaker, date,
   guest, transcript link, or rights status. Every unknown value is explicit.
2. Acquisition, processing, quotation, and publication decisions exist with
   evidence references and dates, or the pilot is limited to metadata-only
   catalogue records with no transcript-derived observations.
3. Pilot batches run through the console with bounded batches, resumed after
   interruption with zero duplicate episodes/observations, and keep all drafts
   local until review and rights gates pass. Dry-run shows zero writes.
4. Every accepted observation validates against the universal schema: stable
   IDs, verified speaker, explicit/inferred relationship labels, normalized
   Scripture references, at least one valid locator, evidence boundary,
   qualifications, AI disclosure, editorial status, and rights snapshot.
5. Public beta or formal publication artifacts for either source pass every
   PRI6-PRI8 gate. Unknown or denied rights never produce a public artifact.
6. Existing Naked Bible artifacts remain byte-identical and existing research
   routes/tests remain unchanged. PRI9 scale and packaging targets remain met
   with both new sources in the synthetic growth fixture.
7. Full required preview regression passes. No CI gate is weakened, skipped, or
   bypassed. Draft PR remains draft until owners approve merge. `git diff --check`
   passes.

## PRI10B - PLAISIO Research Studio guided UX redesign

Status: implemented and ready for review on PR #143 (`Podcast Research
Ingestion Framework and Research Studio`) to `preview` with synthetic fixtures
only; see the [PRI10B report](podcast-ingestion-pri10b-report.md) and the updated
[operational runbook](podcast-ingestion-operations-runbook.md). This is a UX
refinement, not an architecture rewrite; no real podcast was ingested or
published, no CKL scholarship or rights control changed, no merge or promotion
occurred, and actual operator-attended Freebuff synthetic smoke execution
remains outstanding.

The Research Console now presents six primary sections: **Dashboard**,
**Podcasts**, **Research**, **Review**, **Publish**, and **Settings**. All
existing routes and advanced capabilities remain available through secondary
links under their parent section.

- **Dashboard:** actionable work, genuine completed/remaining progress, pending
  reviews, errors, and a prominent **Continue Research** action; technical
  details moved behind advanced views/expandable panels.
- **Podcasts:** searchable source cards, season-grouped episode lists,
  transcript availability, independent rights statuses, research progress,
  episode selection, and read-only Naked Bible compatibility with no
  acquisition or publication controls.
- **Research:** guided `Select Episodes → Prepare Research → Run Freebuff →
  Import Results → Review Observations` flow with one obvious next action per
  state, **Copy Prompt**, copyable documented launch command `freebuff --cwd .`,
  plain-language instructions, bounded read-only proposal polling (no writes,
  no automatic import), explicit validated ingestion, and resumable continuation
  with expiry/interruption/usage-limit messaging that never reassigns completed
  episodes or bypasses limits.
- **Review:** readable observation cards with research claim, podcast/episode,
  Scripture references, classification/grounding, evidence locators, conflicts
  and competing interpretations, and approve/edit/reject/withhold actions; raw
  identifiers and diagnostics moved to expandable panels while preserving human
  confirmation, revisions, and approval bindings.
- **Publish:** plain-language readiness checklist, missing rights/review
  decisions, artifact preview, and links to separately authorized Git actions;
  fail-closed publication gates remain unchanged.
- **Settings:** advanced queue controls, worker diagnostics, prompt management,
  backups, audit history, research quality, registry edits, and synthetic smoke
  testing. The guided `/settings/smoke` screen covers prepare, copy prompt, run
  Freebuff manually, ingest proposal, verify draft observations, and record the
  manual outcome; unfinished smoke jobs require explicit duplicate confirmation,
  acceptance is never automatic, demo and real workspaces are clearly
  distinguished, and identity fields ask for a human name.
- **Visual/accessibility:** preserved olive, parchment, and forest-green
  identity; responsive layouts; semantic controls; keyboard navigation; visible
  focus; minimum 44px touch targets; automatic dark mode via
  `prefers-color-scheme`; no new frontend dependency.

Verification evidence (final PRI1–PRI10B checkpoint, 2026-12-31, baseline
`61af8ca8`): Python PRI2–PRI10B suites passed **218** tests (1 Starlette
deprecation warning) in 113.36s; security, packaging, and release-workflow
suites passed **93** tests in 22.93s; framework validation passed **94**
modules; frontend `node --test tests/frontend/*.test.js` passed **385** tests;
Playwright Chromium `tests/playwright` passed **76** tests in 328.21s; WebKit
`tests/webkit` passed **13** tests in 62.12s; research integrity checks had
**0 failures** (1 documented skip for the absent private transcript cache); and
production Docker build/runtime/security acceptance passed **14/14** checks.
Full details and outstanding manual smoke steps are in
[the PRI10B report](podcast-ingestion-pri10b-report.md).

Limitations: manual operator-attended Freebuff synthetic smoke run remains
outstanding; no real podcast acquisition/ingestion/publication or real GitHub
action occurred; hosted Vercel preview verification remains blocked locally by
missing CLI/project link/token; the updated screenshots were not recaptured; no
manual dark-mode toggle was added; and PRI10 onboarding remains gated on
recorded rights decisions and owner approval.

## Proposed implementation order within phases

1. Schema and fixtures first.
2. Pure validators and deterministic helpers second.
3. Stage execution with dry-run and checkpoints third.
4. Queue, worker orchestration, prompt versioning, and adapters fourth.
5. Extraction and validation fifth.
6. Editorial, rights, and publication backend sixth.
7. Console core UI and local operations seventh.
8. Console security, Git authorization, and deployment exclusion eighth.
9. Runtime adapters, performance, packaging, and offline acceptance ninth.
10. Forgotten Jesus and BEMA pilots last.

## Publication safeguards

- Fail closed on missing rights decision, review, grounding disposition,
  attribution, official source link, disclosure, or required locator.
- Keep formal reviewed scholarship labels separate from AI-assisted beta labels.
- Keep Naked Bible's exact current disclosure text and beta behavior.
- Suppress or reject verbatim transcript overlap beyond the configured word
  threshold (existing Naked Bible beta uses 12-word windows).
- Never publish transcript bodies, audio, private review notes, rights evidence
  bodies, or local paths.
- Require deterministic rebuild verification before an artifact can be used and
  again before it is deployed.
- Keep new sources disabled in runtime configuration until an explicit reviewed
  enablement change. Roll back by disabling the source or restoring its previous
  deterministic artifacts. Never roll back by editing CKL or Naked Bible data.
- The console never deploys, never merges, and never pushes to protected
  branches. Only an explicitly authorized feature branch, commit, and draft pull
  request targeting `preview` are allowed.

## Known risks and mitigations

| Risk | Mitigation |
|---|---|
| Freebuff session ends near the reported one-hour limit | 45-50 minute budget, 40-minute internal stop for new episodes, per-episode atomic checkpoints, resumable prompts without conversation history. |
| Freebuff CLI lacks documented headless/structured-output controls | Worker writes atomic JSON files to an inbox; controller validates files; capability flags prevent unsupported automation. |
| Provider usage/auth limits interrupt work | Stop retries, leave queue `paused`/resumable, show manual resume workflow; never bypass limits or simulate auth. |
| Transcript rights unclear for new podcasts | Four independent rights decisions; metadata-only catalogue allowed when rights unknown; no transcript-derived public content without decisions. |
| Public JSON growth hits Vercel limits | Keep CKL separate, deduplicate artifacts, enforce static/subtotal and per-source size budgets, audit before deployment. |
| Runtime regression from podcast adapters | Preserve dataset-versioned index, source-local failure isolation, equivalence snapshots, prohibition tests, and CKP benchmarks. |
| Accidentally committing private data | Ignored state roots, pre-commit/CI checks, dry-run tests, and artifact scanners reject transcripts/audio/queue files; console Git action blocks private paths. |
| Research Console exposed or deployed by mistake | Localhost default binding, separate database/state root, `.vercelignore` and packaging exclusion tests, no console import in public runtime. |
| Console action runs arbitrary shell or pushes without consent | Fixed adapter allowlist, explicit per-action authorization, protected-branch blocks, fake Git tests, audit log. |
| Duplicate work after crash or re-run | SQLite unique constraints, input fingerprints, idempotent proposal ingest, recovery scans, no re-run of completed episodes. |
| Scope creep into CKL curation | Explicit separation tests and CKL integrity checks in every phase. |
