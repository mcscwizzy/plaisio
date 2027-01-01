# PRI6 implementation report - editorial review, rights verification, and publication artifact backend

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft.

This phase adds the human-only editorial review backend, independent rights
decisions, the fail-closed publication eligibility gate, and deterministic
per-source publication artifact generation with dry-run, verification, and
rollback. It does not begin PRI7, add the Research Console UI, publish real
podcast research, acquire or ingest real Forgotten Jesus or BEMA material,
modify CKL scholarship, change Naked Bible behavior or public artifacts, merge,
or promote to `master`.

All execution uses synthetic fixtures, the deterministic fake worker, and
temporary or ignored local state roots. Review state is stored in a separate
append-only SQLite store (`review.sqlite`) under the isolated local state root;
the PRI4 queue schema version and migrations are unchanged. No transcript body,
private review note, credential, queue database, publication output, or private
state file is tracked.

## Changed and added files

- `framework/research/podcasts/errors.py`: appended stable PRI6 reason codes for
  review decisions/edits, rights validation and revocation, eligibility gate
  failures, and publication verification/rollback failures.
- `framework/research/podcasts/extraction_pipeline.py`: added
  `accepted_observation_records()` returning accepted observation records with
  job, episode, source, registry, and normalized-document context for review
  synchronization.
- `framework/research/podcasts/synthetic_extraction.py`: synthetic observations
  now include `official_source_url` from the episode metadata so the
  publication gate can verify official episode links.
- `framework/research/podcasts/workspace.py`: shared context helper for queue
  state, tracked registry sources, episodes, normalized documents, and
  accepted observation records.
- `framework/research/podcasts/review_store.py`: append-only `ReviewStore` for
  `review.sqlite` with tables `observation_revisions`, `review_decisions`,
  `review_audit`, `rights_decisions`, and `publication_events`. SQLite triggers
  reject updates and deletes on all five tables.
- `framework/research/podcasts/review.py`: `EditorialReviewService`,
  immutable revision synchronization, content/provenance hashing, human-only
  guard, observation inspection/editing, revision comparison, decisions with
  dispositions, explicit batch approval with individual eligibility checks,
  pending/filtered queues, append-only audit export, duplicate/conflict
  signals, and quality reports.
- `framework/research/podcasts/rights.py`: `RightsService` for independent
  acquisition, processing, quotation, and publication decisions with evidence
  reference, scope, attribution requirements, reviewer, decision date, notes,
  episode-scoped overrides, revocation without deleting history, and effective
  source copies for validation.
- `framework/research/podcasts/eligibility.py`: pure
  `evaluate_observation_eligibility()` gate plus `EligibilityService` covering
  approval binding, human reviewer identity, AI disclosure, structural
  validity, grounding disposition, current authorization, quotation
  restrictions and verbatim overlap, source provenance, official episode URL,
  speaker attribution, Scripture relationships, duplicate/conflict
  dispositions, source publication policy, and unanchored/general-research
  withholding.
- `framework/research/podcasts/publication.py`: deterministic per-source
  public artifact and audit manifest builder, public/private content scan,
  dry-run preview, atomic paired file replacement with rollback on write
  failure, backup retention under ignored state, rollback, and fail-closed
  verification against a deterministic rebuild of current approved inputs.
- `framework/research/podcasts/backend.py`: reusable `ResearchBackend`
  composition root exposing review, rights, eligibility, quality, and
  publication services for PRI7 without presentation or HTTP concerns.
- `framework/research/podcasts/__init__.py`: PRI6 public exports.
- `tools/podcast_research.py`: PRI6 CLI groups `review` (queue, inspect, edit,
  decide, batch-approve, compare, history, quality), `rights` (show, record,
  revoke, history), `eligibility` (check, batch), and `publish` (preview,
  generate, verify, rollback); `fixtures validate` now also validates the PRI6
  fixture registry.
- `tests/fixtures/podcast_research/pri6/registry.json`: synthetic two-source
  PRI6 fixture registry derived from PRI5 with `community_beta` allowed alongside
  `draft_only`, a synthetic publication disclosure, and a 12-word quotation
  limit. Source and episode fingerprints were not changed.
- `tests/test_podcast_research_pri6.py`: 10 PRI6 acceptance tests covering the
  full synthetic discovery-to-publication workflow, review revisions and stale
  approvals, rejected and withheld observations, rights independence and
  revocation, duplicate and conflicting-interpretation dispositions, the
  eligibility reason-code matrix, interrupted atomic publication and rollback,
  deterministic rebuild checks, and CLI workflows.
- Documentation updates: this report,
  `docs/podcast-ingestion-roadmap.md`, `docs/podcast-ingestion-architecture.md`,
  and `docs/README.md`.

## Implemented behavior

### 1. Editorial review backend

- Accepted PRI5 observations are synchronized into immutable review revisions
  with content and provenance hashes. Re-syncing the same accepted checkpoint
  does not overwrite a human edit; a genuinely changed accepted observation
  creates a new revision and invalidates prior approval.
- Decisions are limited to `approved`, `rejected`, `changes_requested`, and
  `withheld`. Rejected, changes-requested, and withheld decisions require notes.
  Reviewer identity, decision time, notes, dispositions, and the exact bound
  revision/content/provenance hashes are recorded.
- Only human reviewers can record review decisions, edit observations, or grant
  batch approval. AI/worker/automated identity prefixes and non-human actor
  kinds fail with `REVIEW_HUMAN_REVIEWER_REQUIRED`.
- Edits create immutable revisions and protect status, rights, provenance, and
  identity fields. Revision comparison shows material and provenance changes.
  Material changes produce `stale_approval` until renewed review.
- Filtering supports podcast/source, episode, canonical Scripture reference,
  research subject, verification status, and review state. Pending queues
  exclude rejected, withheld, and approved observations. Explicit batch
  approval evaluates each selected observation individually and reports
  per-observation blocking reason codes.
- Every revision, decision, rights action, publication event, and audit entry
  is append-only. Tests confirm SQLite updates and deletes fail.

### 2. Rights management

- Acquisition, processing, quotation, and publication are independent
  dimensions. Decisions record evidence reference, scope, reviewer, decision
  date, notes, and optional attribution requirements. `not_applicable`
  requires a recorded reason; non-human reviewers are rejected.
- Unknown, denied, or not-granted publication/processing authorization blocks
  the eligibility gate. Quotation status governs excerpt reuse and word limits;
  no quotation permission is required for paraphrase-only observations.
- Episode-scoped decisions override source-scoped effective decisions for that
  episode. Revocation records a new denied decision and audit event without
  deleting review, observation, or rights history. Current rights are re-read
  before publication eligibility checks and verification.

### 3. Publication eligibility gate

- The gate is fail-closed and returns stable machine-readable `reason_codes`
  plus detailed `blocking_reasons` and per-check results.
- It evaluates editorial approval binding (revision, provenance, content hash,
  and human reviewer), structural validity, grounding disposition, current
  rights, transcript availability and verbatim overlap threshold, quotation
  excerpt permission/limit, source attribution, official source URL and
  allowed hosts, AI disclosure, speaker attribution, Scripture relationship
  consistency, source publication policy/channel, unanchored or general
  research withholding, and duplicate/conflict dispositions.
- No automated grounding or duplicate signal grants approval or publication
  eligibility. Recorded reviewer dispositions remain explicit inputs.

### 4. Publication artifact generation

- Per-source output consists of `<source_id>.public.json` and
  `<source_id>.manifest.json`. The public artifact validates against the
  existing universal public-artifact contract using a source copy with current
  effective rights; the manifest is private audit data under the output
  directory and ignored state backup root.
- Only approved, eligible observations are included, sorted by stable
  observation identifiers. The artifact contains source attribution, rights
  statement, stable observation IDs, episode IDs/titles, research subjects,
  Scripture relationships, public locators, AI disclosure, review label,
  provenance hashes, and publication status. The manifest records source/dataset
  metadata, included/excluded observation entries with reason codes, rights
  decision IDs, disclosures, and artifact checksum.
- Output scanning rejects forbidden private/transcript fields, review notes,
  credentials, and local filesystem paths. Blocked observations remain in
  private review state and are listed in the manifest without leaking content.
- Identical approved inputs produce byte-identical artifacts and manifests;
  repeated generation does not rewrite unchanged files and records an event.
  Preview is non-writing. Generation writes a staged temporary pair and
  atomically replaces both files; a simulated failure on the second replace
  restores the previous output and records `publication_failed`. Successful
  replacement of existing output saves a backup under ignored state for
  rollback.
- Verification recomputes the expected artifact and manifest from current
  inputs and fails closed on missing files, tampered bytes, hash mismatches,
  forbidden content, contract errors, or stale authorization/review changes.

### 5. Research Console readiness

- `ResearchBackend` and the service classes expose backend-only methods for
  review queues, inspection, editing, comparisons, batch approval, rights,
  quality reports, audit export, eligibility checks, preview, generation,
  verification, and rollback. CLI handlers are a thin presentation layer over
  these services.
- No HTTP server, UI, template, or PRI7 work was added.

## Outstanding integration acceptance item

The operator-attended Freebuff smoke test remains unexecuted. PRI6 tests use
only synthetic fixtures, the deterministic fake worker, mocked adapters, and
temporary state. Before real podcast pilots, an operator must still run the
documented attended Freebuff proposal workflow and verify that a real
session produces validated proposals accepted through the same queue/review
contracts. This is recorded as an outstanding acceptance item, not a completed
verification.

## Acceptance criteria

1. [x] Only a human reviewer can set review/approval/eligibility states;
   automated or AI-like identities fail with stable codes; reviewed records
   include reviewer identity and timestamp; edits create immutable revisions
   and invalidate stale approvals.
2. [x] Fail-closed eligibility gate matrix rejects missing approval, invalid
   grounding without disposition, unknown/denied publication rights,
   denied/unknown processing, excerpt without quotation permission, missing
   attribution, missing/invalid official source URL, missing/invalid AI
   disclosure, verbatim overlap over threshold, draft-only policy, invalid
   Scripture relationships, unconfirmed speakers, and unresolved
   duplicate/conflict cases with stable reason codes.
3. [x] Deterministic generation produces identical bytes and hashes on repeated
   runs; verification fails closed when inputs, review labels, or rights change
   without regeneration; interrupted output is rolled back atomically.
4. [x] Rights dimensions are independent; `unknown` blocks corresponding
   actions; `not_applicable` requires a reason; revocation preserves history
   and invalidates affected eligibility.
5. [x] General-research/unanchored records stay withheld and are blocked from
   publication artifacts.
6. [x] No transcript bodies, private notes, credentials, unpublished
   observations, or local filesystem paths appear in generated public
   artifacts or manifests; no tracked public artifact changed.
7. [x] Naked Bible public artifacts and workflows remain byte-identical and
   unchanged; existing Naked Bible publication tests pass.
8. [x] `git diff --check` passes.

## Verification

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest -q tests/test_podcast_research_pri6.py` | `10 passed` |
| `.venv/bin/python -m pytest -q tests/test_podcast_research_pri2.py tests/test_podcast_research_pri3.py tests/test_podcast_research_pri4.py tests/test_podcast_research_pri5.py tests/test_podcast_research_pri6.py` | `137 passed` |
| Targeted research regression suite (`tests/test_naked_bible_*.py`, unified research, research trails/category coverage, Narrative Explorer API, CKP4/CKP5, release path sanitization, Vercel packaging) | `175 passed, 1 skipped` |
| `.venv/bin/python tools/validate.py framework/` | `OK — 94 module(s) valid.` |
| `.venv/bin/python tools/podcast_research.py fixtures validate` | `valid: true`, zero errors; includes `pri6_registry` check |
| `.venv/bin/python scripts/check_research_integrity.py --artifacts .bhf-benchmark-evidence/pri6/research-integrity --database .bhf-benchmark-evidence/pri6/ckl-integrity.sqlite` | `tests=7 failures=0 skipped=1`; expected skip is private local transcript cache for Naked Bible beta verify |
| `.venv/bin/python tools/naked_bible_research.py validate` | `valid: true`, 479 unique episode IDs |
| `.venv/bin/python tools/naked_bible_research.py report` | completed; 610 draft observations, 0 approved/publication-eligible |
| Naked Bible public export to `.bhf-benchmark-evidence/pri6/naked_bible_public.json` and `cmp` with `bhf_web/data/naked_bible_public.json` | byte-identical |
| `.venv/bin/python scripts/validate_naked_bible_artifacts.py` | `valid: true`, zero errors |
| `.venv/bin/python tools/naked_bible_public_beta.py verify` | expected exit `1` without private local cache; committed beta artifacts validate separately and hashes are unchanged |
| `git diff --check` | clean |

The operator-attended Freebuff smoke test is outstanding; see the section above.

## Reproduction commands

```sh
.venv/bin/python tools/validate.py framework/
.venv/bin/python -m pytest -q tests/test_podcast_research_pri6.py
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri2.py tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri4.py tests/test_podcast_research_pri5.py \
  tests/test_podcast_research_pri6.py \
  tests/test_naked_bible_research.py tests/test_naked_bible_public_beta.py \
  tests/test_naked_bible_editorial_preview.py \
  tests/test_naked_bible_public_projection.py \
  tests/test_naked_bible_reconciliation.py tests/test_naked_bible_consolidation.py \
  tests/test_naked_bible_verification.py tests/test_naked_bible_batch_runner.py \
  tests/test_unified_research.py tests/test_unified_research_route.py \
  tests/test_research_trails.py tests/test_research_category_coverage.py \
  tests/test_narrative_explorer_api.py tests/test_ckp4_research_index.py \
  tests/test_ckp5_storage_and_scripture.py \
  tests/test_release_path_sanitization.py tests/test_vercel_packaging.py
.venv/bin/python tools/podcast_research.py fixtures validate
mkdir -p .bhf-benchmark-evidence/pri6
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri6/research-integrity \
  --database .bhf-benchmark-evidence/pri6/ckl-integrity.sqlite
.venv/bin/python tools/naked_bible_research.py validate
.venv/bin/python tools/naked_bible_research.py report
.venv/bin/python tools/naked_bible_research.py export-public \
  --output .bhf-benchmark-evidence/pri6/naked_bible_public.json
cmp bhf_web/data/naked_bible_public.json \
  .bhf-benchmark-evidence/pri6/naked_bible_public.json
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python tools/naked_bible_public_beta.py verify  # expected exit 1 without private cache
git diff --check
```
