# PRI4 implementation report - persistent queue, Freebuff-first worker orchestration, and versioned prompt templates

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft.

This phase implements podcast ingestion orchestration only. It does not begin
PRI5, perform real AI research extraction, ingest real podcast research,
implement the Research Console UI, change production behavior, alter CKL
content, modify Naked Bible archives or public artifacts, weaken CI gates,
merge, or promote to `master`.

All queue, worker, template, and proposal tests use synthetic fixtures under
temporary or ignored local state roots. No real Freebuff session, external AI
service, network transcript request, or private credentials were used. No
transcript, credential, private proposal, or queue state is tracked or included
in deployment packages.

## Changed and added files

- `framework/research/podcasts/queue.py`: isolated SQLite queue store with
  schema versioning/migrations, WAL and busy timeout, transactional state
  transitions, leases, append-only triggers, prompt template tables, proposals,
  checkpoints, sessions, artifacts, and structured errors.
- `framework/research/podcasts/orchestration.py`: reusable
  `PodcastQueueService` implementing enqueue, prompt generation, session
  tracking, proposal ingestion/quarantine, pause/resume/retry/cancel, worker
  failure recording, lease recovery, status, history, and template management.
- `framework/research/podcasts/workers.py`: worker adapter interface and
  `freebuff-interactive`, generic `inbox`, and deterministic `fake` adapters,
  plus synthetic proposal construction for tests only.
- `framework/research/podcasts/prompts.py`: template validation, deterministic
  single-pass rendering, template hashing, and untrusted metadata JSON
  sanitization.
- `framework/research/podcasts/prompt_templates/research_extraction_v1.txt`:
  tracked base prompt template with BHF hermeneutical instructions, schema
  requirements, locator conventions, budget/cutoff rules, and untrusted podcast
  metadata delimiters. SHA-256:
  `70bdccc8d4ccad119bdc9439a6e385071a55d345a4ab27690c8280b33fa48689`.
- `framework/research/podcasts/errors.py` and
  `framework/research/podcasts/__init__.py`: PRI4 structured error codes and
  exports.
- `tools/podcast_research.py`: PRI4 `queue` commands for initialization,
  enqueue, next prompt, proposal ingest, status, pause, resume, retry, cancel,
  recover, history, and template list/show/create/activate/rollback/diff/history.
  `fixtures validate` now also validates the PRI4 registry and base template.
- `tests/fixtures/podcast_research/pri4/`: synthetic PRI4 source registry and
  four synthetic episode transcripts. No real podcast material is included.
- `tests/test_podcast_research_pri4.py`: 25 PRI4 acceptance tests.
- Documentation updates: this report,
  `docs/podcast-ingestion-roadmap.md`,
  `docs/podcast-ingestion-architecture.md`,
  `docs/podcast-ingestion-data-contract.md`,
  `docs/podcast-ingestion-registry-and-validation.md`, and
  `docs/README.md`.

## Implemented behavior

### 1. Persistent job queue

- SQLite database at `<state-root>/queue.sqlite`, created only by non-dry-run
  queue operations under the ignored state root (default
  `.bhf-data/podcast-research`). The queue uses WAL mode, foreign keys,
  `busy_timeout`, `schema_migrations`, and `PRAGMA user_version`.
- Schema migration version `1` creates sources, prompt templates and template
  state/events, jobs, per-episode/per-stage `job_episodes`, append-only
  `job_events`, sessions, checkpoints, proposals, artifacts, and errors.
- `job_episodes` tracks each episode and stage independently with attempt count,
  max attempts, revision, assignment hashes/session, acceptance checkpoint, and
  structured last error.
- Job states are `pending`, `running`, `paused`, `retry_wait`, `completed`,
  `failed`, `cancelled`, and `review_required`; episode states omit `paused`
  (paused jobs return running episodes to pending). Explicit transition maps
  reject invalid transitions transactionally.
- Jobs and sessions record lease owner and expiry. `recover` ingests complete
  inbox proposals first, then returns expired incomplete episodes to pending (or
  `review_required` at max attempts), increments attempts, closes active
  sessions, quarantines leftover `.tmp`/`.partial` files, and emits one
  per-episode event. Re-running recovery is idempotent.
- Retries are bounded by `max_attempts`; structured errors use stable error
  codes and error classes. Events append-only triggers reject updates and
  deletes.
- Accepted checkpoints record source/episode/stage input fingerprints and
  immutable revision numbers. Unique constraints protect accepted
  episode/fingerprint and revision identity; proposal rows use a unique
  idempotency key.

### 2. Freebuff-first worker adapter and adapters

- `freebuff-interactive` is operator-attended prompt/inbox mode. It generates
  self-contained copyable prompt files plus an assignment JSON containing the
  exact prompt hash and per-episode input fingerprints.
- Default working budget is 45 minutes; configuration accepts only 45-50
  minutes, with an internal cutoff (default 40 for 45; 45 for 50) before the
  session deadline. Prompts tell the worker not to start new episodes after the
  cutoff. The controller does not claim a Freebuff CLI timeout flag exists.
- Proposals are accepted from atomic JSON inbox files and persisted
  independently per completed episode.
- Continuation prompts are generated only for unfinished episodes and contain no
  prior conversation history. Manual fresh-session continuation works without
  `--continue`; `--continue` is declared only as an existing documented CLI
  flag, with automatic session chaining disabled.
- The adapter reports `structured_output: false`, `headless: false`,
  `timeout_control: false`, `auto_chain: false`, and no automated stop command.
  It never invents CLI arguments, simulates keyboard input, or launches an
  unattended Freebuff chain.
- Usage/authentication limits pause the job, stop the session record, preserve
  completed proposals, record a non-retryable structured limit error, and never
  trigger automatic retry. Operator resume creates a fresh continuation prompt.
- A deterministic `fake` adapter supports interruption after N episodes,
  partial temp files, usage-limit stops, and selected episode emission. A
  generic `inbox` adapter shares the same file-inbox contract.
- The Freebuff workspace guard snapshots tracked `git status --porcelain` entries
  and quarantines proposals with `WORKER_WORKSPACE_TRACKED_CHANGES` if tracked
  files change during a session.

### 3. Versioned prompt templates

- Tracked base template version 1 is loaded into the local queue database, with
  local revisions created by explicit operator action. Each version stores
  content, SHA-256, parent version, creator, notes, status, and timestamps.
- Activation and rollback require explicit confirmation and append audited
  template events. `queue template diff` returns a unified diff and hashes for
  two versions; history returns versions and events.
- Jobs record their active template ID, version, and hash at enqueue time.
  Historical jobs keep their original template version/hash after a new template
  is activated; new jobs use the newly activated version.
- Templates must include the untrusted metadata variable and delimiters.
  Untrusted episode metadata is serialized as JSON with escaped angle brackets
  and control/line-separator characters inside a single data block. Rendering is
  single-pass and deterministic, does not re-expand placeholders in metadata,
  and includes no credentials or conversation history.
- No AI extraction is implemented here; PRI5 remains responsible for extraction.

### 4. Proposal inbox, validation, and recovery

- Proposal files are read from `<state-root>/inbox/<job-id>/` and written
  atomically by workers using same-directory temp files and replacement.
- Validation verifies job/source/episode assignment, duplicate observation IDs,
  schema and field rules, normalized transcript scope, locator rules, and
  assignment prompt hash. Malformed, oversized, conflicting, out-of-scope, and
  schema-invalid proposals are quarantined with structured reasons and error
  rows; files are moved under `quarantine/proposals/<job-id>/`.
- Repeated ingestion of the same file or equivalent proposal resolves to the
  existing accepted checkpoint with zero new checkpoints or events. Different
  content for the same episode/input fingerprint is a conflict and is
  quarantined instead of overwriting the accepted revision. Concurrency tests
  confirm one accepted revision under simultaneous ingestion.
- Proposals from superseded assignments are rejected. An expired current
  assignment is safely reconciled only when the proposal matches the current
  session assignment; otherwise it is rejected. Paused/inactive jobs reject new
  acceptance until resumed.
- Prompt generation checks `rights.processing.status == "granted"` before
  exposing source material externally. Missing authorization raises
  `PROCESSING_NOT_AUTHORIZED` and writes no prompt, session, or inbox.
- Accepted checkpoints write immutable checkpoint files under
  `checkpoints/queue/<job-id>/<episode-hash>/rNNNN.json` and are accepted in
  the same write transaction as proposal/checkpoint rows and the
  `proposal_accepted` event.

### 5. CLI operations and reuse

- `tools/podcast_research.py queue ...` delegates to `PodcastQueueService`
  rather than embedding business logic in CLI output formatting. The same
  service API is intended for Research Console reuse.
- Commands: `init`, `enqueue`, `next-prompt`, `ingest`, `status`, `pause`,
  `resume`, `retry`, `cancel`, `recover`, `history`, and `template`
  `list`/`show`/`create`/`activate`/`rollback`/`diff`/`history`.
- Queue commands support `--state-dir`, `--dry-run`, and `--json`. Dry-run
  performs zero persistent writes. Exit code `0` is success/dry-run, `2` is
  blocked by processing authorization or a paused job, and `1` is an error.
  Template activation/rollback without `--confirm` exits `1` with
  `PROMPT_TEMPLATE_CONFIRMATION_REQUIRED`.

## Measured verification results

Run from the isolated worktree using `.venv/bin/python` and ignored evidence
roots. No real podcast transcript or AI service was used.

| Check | Measured result |
|---|---|
| `python tools/validate.py framework/` | Exit `0`: `OK — 94 module(s) valid.` |
| `python -m pytest -q tests/test_podcast_research_pri4.py` | Exit `0`: `25 passed in 3.21s`. |
| Targeted regression set (PRI4, PRI3, PRI2, Naked Bible research/public beta/editorial preview/public projection/reconciliation/consolidation/verification/batch runner, unified research/route, research trails, research category coverage, Narrative Explorer API, CKP4, CKP5, release path sanitization, Vercel packaging) | Exit `0`: `290 passed, 1 skipped, 1 warning in 35.35s`. The skip is the existing Naked Bible deterministic transcript rebuild requiring private local transcript cache. |
| `python tools/podcast_research.py fixtures validate` | Exit `0`, `valid: true`, 0 errors; checks include `pri4_registry` (1 synthetic source) and `prompt_template`. |
| `python scripts/check_research_integrity.py --artifacts .bhf-benchmark-evidence/pri4/research-integrity --database .bhf-benchmark-evidence/pri4/ckl-integrity.sqlite` | Exit `0`: `tests=7 failures=0 skipped=1`; CKL JSON validation, CKL SQLite build/verify, Naked Bible archive validate/report, and beta artifact validation pass. `naked-bible-beta-verify` skipped with its existing private-cache reason. |
| `python tools/naked_bible_research.py validate` | Exit `0`; stdout SHA-256 `c8cbecec28ff6e045a0f020db33b9aae6d237e5e028a6671f4b83d42f15fdd6c` (unchanged from PRI3 baseline). |
| `python tools/naked_bible_research.py report` | Exit `0`; stdout SHA-256 `a079218a7995d6d306d0a4ca8bd6660b5a34566c928ddcde32b504ac50668ffd` (unchanged). |
| `python tools/naked_bible_research.py export-public --output <ignored path>` | Exit `0`; exported file SHA-256 `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95`, byte-identical to committed `bhf_web/data/naked_bible_public.json`. |
| `python scripts/validate_naked_bible_artifacts.py` | Exit `0`; stdout SHA-256 `de5cf508030fc07dc4aa60057196a06941c3d6034974f374c500620ca7f0253e` (unchanged). |
| `python tools/naked_bible_public_beta.py verify` | Exit `1`, pre-existing condition: deterministic rebuild reports mismatches because the private local transcript cache is not present; committed artifacts validate separately and hashes are unchanged. No files changed. |
| `git diff --check` | Exit `0`. |

### PRI4 acceptance coverage measurements

- **State transitions:** test `test_job_state_transitions_cover_all_pairs_and_reject_invalid`
  checks every job state pair, accepts only explicit transitions, rejects
  invalid transitions with `QUEUE_INVALID_STATE_TRANSITION`, and verifies
  terminal episode immutability.
- **Crash recovery and full synthetic workflow:** test
  `test_crash_recovery_after_lease_expiry_is_idempotent_and_resumes_without_duplicates`
  runs a four-episode fake-worker batch, interrupts after two completed
  proposals with a leftover partial temp file, confirms early recovery does not
  steal a live lease, expires the lease, recovers two accepted proposals and
  returns two episodes to pending with attempt count incremented and one
  `lease_recovered` event per incomplete episode, confirms repeat recovery emits
  zero duplicate events/errors/checkpoints, and completes a fresh continuation
  session. Final measured state: 4 accepted `proposal_accepted` events, 4
  accepted episode checkpoints, 1 job row, 4 episode rows, `completed` status,
  and 2 duplicate inbox observations with zero duplicate accepted results.
- **Idempotency, conflicts, and concurrency:** tests cover repeated ingestion of
  the same file and renamed copy (one checkpoint/event), conflicting content
  quarantined with `PROPOSAL_CONFLICT`, concurrent claims with one winner and
  `QUEUE_LEASE_NOT_HELD` for other owners, and concurrent proposal ingestion
  resulting in one accepted proposal/checkpoint and one quarantined conflict.
- **Failure handling:** tests cover malformed JSON, wrong episode ID,
  out-of-scope observation, missing field, duplicate observation ID, bounded
  retry failure, transport failure with structured retry-wait, and usage/auth
  limit pause preserving completed work with no automatic retry.
- **Session budget and continuation:** tests verify default 45-minute budget and
  40-minute cutoff, accepted 50-minute budget, rejected outside-range and invalid
  cutoff values, and a half-complete job continuation prompt containing only
  unfinished episode IDs and completing with a new empty fake session without
  `--continue`.
- **Templates and untrusted data:** tests verify two versions with distinct
  hashes, diff, explicit activation/rollback audit, job retention of original
  template version/hash, deterministic rendering, no credentials/history, and
  escaped malicious metadata that cannot close the untrusted block.
- **History and isolation:** tests verify ordered per-episode history, error
  logs excluding secret tokens and transcript bodies, dry-run zero-write
  snapshots, tracked-state path rejection, `.gitignore`/`.vercelignore`
  hygiene, and no production runtime service importing queue/worker code.
- **CLI:** `test_cli_queue_operations_work_end_to_end` exercises init, enqueue,
  next prompt, fake proposal completion, ingest, status, history, template
  create/activate/rollback/diff/list/history, pause/resume/cancel/recover
  dry-run, and `fixtures validate`.

## PRI3 pilot-readiness carry-forward requirements

The following PRI3 limitations are recorded in the roadmap as future
pilot-readiness requirements before PRI10 pilots:

- **Raw PDF extraction:** PRI3 normalizes UTF-8 text extracted from
  PDF/form-feed pages, plain text, HTML, and timed markers. It does not parse raw
  PDF binary streams. A pilot that depends on source PDFs must either add
  deterministic PDF text extraction preserving the locator contract or require a
  documented operator-provided pre-extracted text artifact.
- **Same-URL transcript refresh:** unchanged metadata and URL skip acquisition
  with zero network requests. Changed bytes at the same URL require changed
  metadata/URL or an explicit `--force` acquisition refresh. A pilot must either
  document and test the operator refresh procedure or add deterministic checksum
  revalidation.

## Compatibility evidence

No CKL JSON, CKL SQLite input, NE-9C curation, NE-10 bridge record, Naked Bible
archive, or public artifact changed.

| Artifact | Baseline SHA-256 | Resulting SHA-256 | Result |
|---|---|---|---|
| `bhf_web/data/naked_bible_public.json` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | Byte-identical |
| `bhf_web/data/naked_bible_public_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `bhf_web/data/naked_bible_community_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `framework/research/naked_bible/archive.json` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | Unchanged input |
| `docs/narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-audit.json` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | Unchanged input |

`vercel.json` `includeFiles`, `.vercelignore`, and `MANIFEST.in` remain
unchanged. No production runtime service imports the queue, worker, or
orchestration modules.

## Limitations and notes

- The Freebuff adapter was tested for prompt/assignment generation, capability
  declarations, workspace-change guard behavior, and synthetic proposal inbox
  acceptance. No actual interactive Freebuff session was run, and no real
  Freebuff credentials or account were used. Freebuff remains an
  operator-attended workflow; unsupported headless/structured-output/timeout or
  automatic chaining behavior is not claimed.
- Queue tests prove orchestration and validation with synthetic proposals only.
  Actual AI research extraction remains PRI5.
- The Research Console UI is not implemented; `PodcastQueueService` is designed
  for later reuse by that local-only application.
- The Naked Bible public beta `verify` command continues to exit `1` because the
  private local transcript cache is not present; committed public-beta artifacts
  validate separately and their hashes are unchanged.
- No full browser suite, Playwright suite, Docker build, Vercel hosted bundle,
  or production release gate was run; no production behavior, deployment
  configuration, or public artifact input changed.

## Implementation acceptance checklist

1. [x] Isolated SQLite queue has schema versioning/migrations, WAL/busy
   timeout, per-episode/per-stage tracking, required states, transactional
   transitions, leases/expiry/crash recovery, bounded retries, structured
   reasons, idempotent acceptance, append-only events, input fingerprints, and
   immutable revisions.
2. [x] Freebuff operator-attended adapter generates self-contained prompts,
   enforces 45-50 minute budgets (default 45) with internal cutoff, accepts
   atomic inbox JSON proposals, persists completed episodes independently,
   generates unfinished-only continuation prompts, and stops/preserves progress
   on auth/usage limits without invented flags, simulated keys, or automatic
   chaining. Fake and generic inbox adapters exist.
3. [x] Versioned prompt templates include BHF instructions, schema
   requirements, episode/source metadata and locators, hashes, revision history,
   explicit activation/rollback/diff, historical job retention, and untrusted
   material protection. No AI extraction is implemented.
4. [x] Proposal inbox implements atomic submission, schema/assignment
   verification, duplicate detection/conflict protection, quarantine, checkpoint
   acceptance, expired/superseded assignment handling, and safe reconciliation;
   private state stays outside tracked files and processing authorization gates
   external exposure.
5. [x] CLI includes enqueue, status, next prompt, ingest, pause, resume, retry,
   cancel, recover, history, and prompt template management backed by reusable
   service code, with dry-run and documented exit codes.
6. [x] Tests cover interrupted workers, expired leases, malformed proposals,
   repeated ingestion, concurrent claims, partial batch completion, prompt
   version changes, session budget handling, and fresh-session continuation.
7. [x] Full synthetic four-episode fake-worker workflow demonstrates halfway
   interruption, lease recovery, fresh continuation, and zero duplicate accepted
   results.
8. [x] PRI4 acceptance checks, targeted regressions, framework validation,
   research integrity checks, artifact equivalence checks, and `git diff --check`
   pass; expected private-cache skip/failure is reported accurately.
9. [x] PRI3 PDF extraction and same-URL refresh limitations are recorded as
   future pilot-readiness requirements.
10. [x] Report created and roadmap/docs updated; draft PR remains draft; no
    PRI5, real research ingestion, Console UI, production behavior change,
    merge, or promotion to `master`.

## Reproduction commands

```sh
.venv/bin/python tools/validate.py framework/
.venv/bin/python -m pytest -q tests/test_podcast_research_pri4.py
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri4.py tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri2.py tests/test_naked_bible_research.py \
  tests/test_naked_bible_public_beta.py tests/test_naked_bible_editorial_preview.py \
  tests/test_naked_bible_public_projection.py tests/test_naked_bible_reconciliation.py \
  tests/test_naked_bible_consolidation.py tests/test_naked_bible_verification.py \
  tests/test_naked_bible_batch_runner.py tests/test_unified_research.py \
  tests/test_unified_research_route.py tests/test_research_trails.py \
  tests/test_research_category_coverage.py tests/test_narrative_explorer_api.py \
  tests/test_ckp4_research_index.py tests/test_ckp5_storage_and_scripture.py \
  tests/test_release_path_sanitization.py tests/test_vercel_packaging.py
.venv/bin/python tools/podcast_research.py fixtures validate
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri4/research-integrity \
  --database .bhf-benchmark-evidence/pri4/ckl-integrity.sqlite
.venv/bin/python tools/naked_bible_research.py validate
.venv/bin/python tools/naked_bible_research.py report
.venv/bin/python tools/naked_bible_research.py export-public \
  --output .bhf-benchmark-evidence/pri4/naked_bible_public.json
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python tools/naked_bible_public_beta.py verify
git diff --check
```
