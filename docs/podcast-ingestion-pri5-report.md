# PRI5 implementation report - model-independent research extraction and validation

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft.

This phase adds Stages 5-9 contracts and deterministic validation over the
synthetic PRI4 queue and worker workflow. It does not begin PRI6, acquire or
ingest real Forgotten Jesus or BEMA research, publish observations, alter CKL
scholarship, modify Naked Bible archives/public artifacts, add the Research
Console UI, merge, or promote to `master`.

All execution uses synthetic transcripts, the deterministic fake worker, and the
generic inbox adapter under temporary or ignored local state roots. No real
podcast transcript was sent to an external model or Freebuff session. No
credential, transcript body, proposal, queue database, or private state file is
tracked.

## Changed and added files

- `framework/research/podcasts/errors.py`: PRI5 error codes for chunk
  coverage/overlap/scope, trail relationships, grounding, duplicates, and
  validation reports.
- `framework/research/podcasts/prompts.py` and
  `framework/research/podcasts/prompt_templates/research_extraction_v2.txt`:
  lazy-seeded PRI5 template (`research-extraction-pri5`) v2 with category
  guidance, explicit/inferred Scripture rules, chunk coverage, untrusted
  transcript handling, and no forced category output. SHA-256:
  `ecb14fdce92040080647e102b1d215640584fbb91a49d7d60f6c2421a6741910`.
  The PRI4 base template v1 and its SHA-256 remain unchanged.
- `framework/research/podcasts/schema/observation.schema.json` and
  `proposal.schema.json` plus `validators.py`: optional PRI5
  `research_trail_relationships` on observations and `chunk_coverage` on
  proposals, with structural validation. Schema version remains `1.0`; no queue
  schema migration or version bump.
- `framework/research/podcasts/chunking.py`: bounded normalized-transcript
  chunk plans, assigned-chunk selection, proposal coverage validation, overlap/
  out-of-scope rejection, and cumulative coverage evaluation with unprocessed
  chunk reporting.
- `framework/research/podcasts/scripture_mapping.py`: canonical reference
  normalization via existing repository parser helpers, explicit versus
  inferred relationship construction, mention discovery, and mapping reports.
  Supports chapter, exact verse range, cross-chapter range, book aliases, and
  unanchored general research without inventing references.
- `framework/research/podcasts/classification.py`: shared subject ID and
  evidence classification validation/reporting. Unknown values produce
  validation errors; no guessed subjects or forced category coverage.
- `framework/research/podcasts/grounding.py`: deterministic automatic grounding
  for locators, speakers, source revisions, relationship basis/terms, claim term
  coverage, page/timestamp presence, and prompt-injection candidates.
- `framework/research/podcasts/duplicates.py`: deterministic exact-ID, exact
  content, near-duplicate, and conflict detection within episodes, across
  episodes, and across sources. Suggestions/history only; no auto-delete,
  auto-combine, or independent-attribution loss.
- `framework/research/podcasts/extraction_pipeline.py`: reusable
  `ResearchExtractionPipeline` over immutable accepted queue checkpoints with
  deterministic per-episode/job validation reports, coverage reports, duplicate
  reports, append-only duplicate history under ignored state, and explicit
  `reviewed: false`/`publication_eligibility_granted: false` outputs.
- `framework/research/podcasts/synthetic_extraction.py`: synthetic PRI5
  proposal builder and behavior switches for test-only fabricated locators,
  ambiguous speakers, unanchored records, fabricated relationships, forced
  duplicates/texts, and category variation.
- `framework/research/podcasts/workers.py`: PRI5 synthetic extraction mode for
  fake and generic inbox paths (same validated observation structure), and
  workspace snapshot digests for already-dirty tracked files so pre-existing
  edits are detected on verify.
- `framework/research/podcasts/orchestration.py`: PRI5 lazy template seeding,
  assigned chunk plans/fingerprints in prompts, chunk coverage validation on
  ingress, partial acceptance checkpointing with pending resume, cumulative
  complete-coverage completion, overlap/scope rejection, immutable accepted
  checkpoint retention, and recovery hooks.
- `framework/research/podcasts/queue.py`: read-only `accepted_checkpoints`
  accessor. Existing append-only triggers and transactional boundaries remain.
- `framework/research/podcasts/__init__.py`: PRI5 public exports.
- `tools/podcast_research.py`: PRI5 `queue coverage`, `queue validate`, and
  `queue duplicates` commands; `fixtures validate` validates the PRI5 registry
  and template.
- `tests/fixtures/podcast_research/pri5/`: synthetic two-source registry and
  nine synthetic transcripts covering explicit/inferred references, long
  chunking, ambiguous speakers, conflicts, duplicates, unanchored records,
  page/timestamp locators, cross-source overlap, and a prompt-injection line.
- `tests/test_podcast_research_pri5.py`: 12 PRI5 acceptance tests.
- Documentation updates: this report,
  `docs/podcast-ingestion-roadmap.md`,
  `docs/podcast-ingestion-architecture.md`,
  `docs/podcast-ingestion-data-contract.md`,
  `docs/podcast-ingestion-registry-and-validation.md`, and
  `docs/README.md`.

## Implemented behavior

### 1. Model-independent extraction and worker integrity

- PRI5 reuses the PRI4 queue, assignment hashes, prompt versions, leases,
  proposal inbox, and checkpoint model. `research-extraction-pri5` templates
  are lazily seeded on first use so existing PRI4 template lists and base v1
  hashes stay intact.
- The fake worker and the generic inbox adapter produce/accept the same
  validated observation structure for the same synthetic transcript. Terminal
  conversation text is never accepted; only validated proposal files are
  ingested. Malformed, conflicting, wrong-adapter, inactive-job, expired/
  superseded-assignment, and duplicate-ID proposals quarantine with structured
  reasons and history.
- Transcripts are treated as untrusted data. The PRI5 prompt delimits them and
  instructs the worker to ignore instructions inside transcript text. The
  synthetic explicit fixture includes an embedded instruction to mark an
  observation reviewed/eligible; validation does not grant either state and
  flags the candidate.
- Prompt/hash/assignment checks remain enforced. Accepted checkpoint files and
  SQLite rows are immutable revisions; partial acceptance writes a checkpoint,
  stops the session, returns the episode/job to `pending`, and resumes on a
  fresh prompt. Re-running unchanged proposals does not duplicate acceptance.
- Workspace snapshots hash the contents of tracked files that were already dirty
  when a worker session started; changed content and new tracked changes fail
  verification. Filesystem temp remnants are quarantined on recovery, and
  recovery tests cover checkpoint filesystem/SQLite revision boundaries and
  duplicate observation-ID rejection.

### 2. Long-episode chunking and resumable coverage

- Normalized transcript chunks are grouped into bounded extraction chunk plans
  with stable chunk indices and locators.
- Each PRI5 prompt assignment contains only the next unfinished chunks (up to
  the bounded assignment size) and prior accepted coverage summaries. Proposals
  declare `chunk_coverage`; ingress rejects out-of-scope chunks and duplicate/
  overlapping chunk coverage, and validates that newly covered chunks do not
  conflict with prior revisions.
- A proposal covering only assigned chunks records partial coverage, preserves
  its accepted checkpoint, and leaves the episode/job resumable. Completion is
  claimed only when cumulative recorded coverage covers every planned chunk.
  Reports include covered/missing chunks and flag any episode whose status
  claims completion without recorded full coverage.

### 3. Scripture mapping, classification, and unanchored records

- Reference strings are checked against the repository's canonical Scripture
  parser outputs, including book aliases, single chapters, exact verse ranges,
  and cross-chapter ranges. Invalid book names, malformed ranges, duplicate
  references, a reference in both primary/related roles, array/relationship
  mismatches, and wrong relationship basis are rejected structurally.
- Explicit speaker citations use `relationship_basis: explicit`; thematic
  associations use `inferred` with a basis note. Explicit passages never become
  inferred solely because interpretation is contested, and inferred links are
  never stored as explicit citations.
- Optional `research_trail_relationships` candidates are schema/validator
  checked and remain candidates for later review.
- Classification uses shared subject IDs and evidence classifications. Unknown
  subjects/classifications produce validation errors; empty categories are not
  forced.
- An explicitly unanchored (general-research) record stays a draft with no
  invented reference and no invented locator, matching existing Naked Bible
  withheld/no-supported-passage behavior.

### 4. Deterministic source grounding

- Grounding verifies locator resolution and bounds, page/timestamp presence,
  speaker attribution against source metadata/normalized transcript, source
  revision consistency, relationship basis and supporting passages, and claim
  term coverage against resolved locator windows.
- Automated statuses distinguish `not_applicable` (unanchored withheld/general
  records), `not_found` (unresolved/out-of-range locators), 
  `clarification_required` (speaker, revision, or relationship-term issues),
  `insufficient` (structural or low claim-term coverage), and automated
  `confirmed`. `confirmed` is automated evidence only: it never sets
  `reviewed: true` or publication eligibility. Lexical overlap alone is
  explicitly not treated as truth.
- Grounding is deterministic for the same normalized source and observation
  revision. Re-running validation reports for unchanged input produces no state
  change and identical report bytes.

### 5. Duplicate and conflict detection

- Duplicate reports detect exact observation-ID duplicates, exact content
  duplicates, near-duplicate pairs by deterministic token/sequence similarity,
  and conflicting-interpretation overlaps within episodes, across episodes, and
  across sources.
- Different speakers with similar/duplicate formulations remain independently
  attributed. Conflicting interpretations are retained.
- Flags and append-only history events include reason codes and actions.
  `auto_deleted`, `auto_combined`, and `auto_merged` remain false; no prior
  accepted observation is edited or deleted. Duplicate history and validation
  reports stay under the ignored local state root.

## Verification evidence

Commands run on the final tree (Python from the worktree `.venv`):

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest -q tests/test_podcast_research_pri5.py` | `12 passed` |
| PRI2-PRI5 plus targeted research regression command in "Reproduction commands" below | `302 passed, 1 skipped` (expected private-cache-dependent Naked Bible test skip) |
| `.venv/bin/python tools/validate.py framework/` | `OK — 94 module(s) valid.` |
| `.venv/bin/python tools/podcast_research.py fixtures validate` | `valid: true`, zero errors; includes PRI5 fixture registry and PRI5 template checks |
| `.venv/bin/python tools/naked_bible_research.py validate` | `valid: true`, 479 unique episode IDs |
| `.venv/bin/python tools/naked_bible_research.py report` | completed; 610 draft observations, 0 approved/publication-eligible |
| Naked Bible public export to `.bhf-benchmark-evidence/pri5/naked_bible_public.json` | byte-identical to `bhf_web/data/naked_bible_public.json` |
| `.venv/bin/python scripts/validate_naked_bible_artifacts.py` | `valid: true`, zero errors |
| `.venv/bin/python scripts/check_research_integrity.py --artifacts .bhf-benchmark-evidence/pri5/research-integrity --database .bhf-benchmark-evidence/pri5/ckl-integrity.sqlite` | `tests=7 failures=0 skipped=1`; expected skip is private `plaisio-source-cache/text` Naked Bible beta verify; CKL JSON/SQLite build/verify and archive/artifact validation passed |
| `.venv/bin/python tools/naked_bible_public_beta.py verify` | expected exit `1` because private local transcript cache is absent; committed beta artifacts validate separately and hashes are unchanged |
| `git diff --check` | passed |

### PRI5 test coverage

`tests/test_podcast_research_pri5.py` tests cover:

1. Template lazy seeding, base-template hash preservation, versioned prompt
   selection, category guidance, and untrusted-data instructions.
2. Scripture mapping for explicit/inferred relationships, canonical forms,
   book aliases, cross-chapter ranges, cross-references, unanchored records, and
   trail relationship candidates.
3. Classification validation with shared IDs, unknown classification errors, and
   no guessed/forced categories.
4. Long-episode bounded chunking, partial acceptance checkpoint/resume, overlap
   and out-of-scope rejection, unprocessed chunk tracking, and no completion
   claim without recorded coverage.
5. Grounding for resolved locator, out-of-range/fabricated locator, confirmed/
   unconfirmed speaker, low claim-term coverage, relationship term not found,
   timestamp and page presence, missing page, source revision mismatch, and
   deterministic `reviewed: false`.
6. Prompt injection handling, fake-versus-inbox observation equivalence,
   quarantine of malformed/disallowed-status proposals, and no terminal
   conversation acceptance.
7. Duplicates within/across episodes and sources, independent attribution for
   different speakers, conflicts retained, exact-ID/same-content/near-duplicate
   detection, history reasons, and no auto-delete/auto-combine.
8. Worker integrity: recovery boundaries, immutable checkpoints, duplicate ID
   rejection, temp-file quarantine, and detection of changes to already-dirty
   tracked files.
9. Proposal contract rejections for missing `prompt_sha256`, missing input
   fingerprint, missing session/worker metadata, assigned episode mismatch,
   duplicate observation IDs, missing locators, unnormalized references, wrong
   relationship basis, and primary/related role conflicts; valid synthetic
   proposals pass.
10. Deterministic grounding/reporting and unchanged filesystem state on repeated
    validation; CLI coverage/validate/duplicates commands.

## Optional operator-attended Freebuff synthetic smoke procedure

This procedure is optional and operator-attended. It must use only the synthetic
PRI5 fixtures and an isolated ignored state root. Do not use real transcripts,
real source registries, private credentials, or production state, and do not
paste real podcast material into a Freebuff session. It was not run during this
phase; CI uses the fake and generic inbox adapters only.

1. Prepare a fresh synthetic state root under ignored `.bhf-data/`:

   ```sh
   .venv/bin/python - <<'PY'
   import importlib.util
   from pathlib import Path

   spec = importlib.util.spec_from_file_location(
       "pri5_fixtures", "tests/test_podcast_research_pri5.py"
   )
   module = importlib.util.module_from_spec(spec)
   spec.loader.exec_module(module)
   state_dir, _ = module.prepare_pri5_state(Path(".bhf-data/pri5-smoke"))
   print(state_dir)
   PY
   ```

2. Initialize the isolated queue and enqueue one synthetic episode with the
   Freebuff-interactive adapter and PRI5 template. Use a fresh state root so no
   prior job/episode state is reused:

   ```sh
   .venv/bin/python tools/podcast_research.py queue init \
     --state-dir .bhf-data/pri5-smoke/state --json
   .venv/bin/python tools/podcast_research.py queue enqueue \
     --state-dir .bhf-data/pri5-smoke/state \
     --source pri5-workshop \
     --episode pri5-workshop:ep-inferred \
     --registry tests/fixtures/podcast_research/pri5/registry.json \
     --adapter freebuff-interactive \
     --template-id research-extraction-pri5 \
     --batch-size 1 --budget-minutes 45 --json
   .venv/bin/python tools/podcast_research.py queue next-prompt \
     --state-dir .bhf-data/pri5-smoke/state --job <job_id> --json
   ```

3. Open a Freebuff interactive session manually (operator-attended only). Give
   the session the generated `prompt_path`; it contains only synthetic transcript
   delimiters, the assigned chunk, hashes, and the output contract. Instruct it
   to write one atomic JSON proposal file to `inbox_path` matching the
   assignment, including `chunk_coverage`. Do not accept terminal conversation
   output as the proposal. For a chunked smoke path, enqueue
   `pri5-workshop:ep-long` instead and repeat prompts/proposals across assigned
   chunks to exercise partial acceptance and resume.

4. Ingest and validate the synthetic proposal:

   ```sh
   .venv/bin/python tools/podcast_research.py queue ingest \
     --state-dir .bhf-data/pri5-smoke/state --job <job_id> --json
   .venv/bin/python tools/podcast_research.py queue coverage \
     --state-dir .bhf-data/pri5-smoke/state --job <job_id> --json
   .venv/bin/python tools/podcast_research.py queue validate \
     --state-dir .bhf-data/pri5-smoke/state --job <job_id> --json
   .venv/bin/python tools/podcast_research.py queue duplicates \
     --state-dir .bhf-data/pri5-smoke/state --job <job_id> --json
   ```

5. Confirm the report shows `reviewed: false`,
   `publication_eligibility_granted: false`, recorded coverage only for the
   assigned synthetic chunks, and no review/publication state granted. Keep the
   ignored smoke state local or remove that specific synthetic smoke directory
   when finished.

## Compatibility evidence

No CKL JSON, CKL SQLite input, NE-9C curation, NE-10 bridge record, Naked Bible
archive, or public artifact changed. No public runtime service imports the
queue, worker, extraction, grounding, or pipeline modules.

| Artifact | Baseline SHA-256 | Resulting SHA-256 | Result |
|---|---|---|---|
| `bhf_web/data/naked_bible_public.json` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | `8047e893932eb6d89beb263b42a99563e033cf77cf4102b3aa5cd8b7174a0a95` | Byte-identical |
| `bhf_web/data/naked_bible_public_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `bhf_web/data/naked_bible_community_beta.json` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | `b4b3e627e88480307fb81af1ee74c4de7512c1f92155852c3b71bd902958fa7e` | Byte-identical |
| `framework/research/naked_bible/archive.json` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | `aec2039b5c92202827d9386ba344ecd131097030b35e78ac4771177084c4656e` | Unchanged input |
| `docs/narrative-explorer/naked-bible-transcript-audit/public-beta/public-beta-audit.json` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | `6a01d13c3b09989e5b658550eacc12f02696c148d4717128233dd1dea2ca82e0` | Unchanged input |

Naked Bible public export matched `bhf_web/data/naked_bible_public.json`
byte-for-byte (`cmp` exit `0`). Packaging and deployment configuration files
were not changed.

## Limitations and notes

- No real AI extraction, real Freebuff session, real podcast transcript, or
  external model call occurred. PRI5 acceptance proves the contract and
  deterministic validation with synthetic material and adapters.
- Grounding is automated and heuristic. Term coverage, locator resolution, and
  relationship checks do not establish truth or replace human scholarly
  verification; ambiguous or low-overlap cases are flagged for editorial
  review. Lexical overlap alone never establishes truth.
- Duplicate detection uses deterministic similarity thresholds and flags
  candidates only. Human disposition remains PRI6; no automatic deletion,
  merging, or conflict resolution is performed.
- Chunk coverage proves recorded inspection bounds only. It does not prove
  semantic completeness of extracted observations, and the system never claims
  coverage beyond recorded chunk coverage.
- The Naked Bible public beta `verify` command continues to exit `1` because
  private local transcript cache is absent; committed archive/public beta
  artifacts validate separately and their hashes are unchanged.
- No Research Console UI, editorial review backend, rights verification backend,
  or publication artifact builder was implemented (PRI6+). No browser,
  Playwright, Docker, or production release suites were run because no runtime,
  UI, deployment, or public artifact behavior changed.

## Implementation acceptance checklist

1. [x] Extraction through fake worker and generic inbox adapter produces the
   same validated observation structure for the same synthetic transcript;
   terminal conversation text is never used as acceptance source.
2. [x] Proposal validation rejects missing `prompt_sha256`, missing input
   fingerprint, missing worker/session metadata, assigned episode mismatch,
   duplicate observation IDs, out-of-scope observations, unnormalized
   references, and missing locators; valid synthetic proposals pass.
3. [x] Scripture validation rejects invalid book names, malformed ranges,
   duplicate references, primary/related role conflicts, and wrong relationship
   basis; canonical alias/chapter/range/cross-chapter forms are accepted.
4. [x] Grounding tests cover locator resolves, locator out of range, confirmed/
   unconfirmed speaker, low claim-term coverage, relationship term not found,
   timestamp present, page present, and missing page; automated statuses never
   grant `reviewed`.
5. [x] Grounding and validation reports are deterministic for unchanged input;
   re-running produces identical report hashes and no filesystem state change.
6. [x] Classification uses shared subject IDs and evidence classifications;
   unknown values produce validation errors without guessed subjects.
7. [x] Duplicate detection catches exact ID duplicates, exact content hash
   duplicates, near-duplicate pairs, and conflicts; rejected duplicates remain
   in history with reason and are never auto-deleted/combined.
8. [x] Unanchored records remain drafts without invented references, matching
   existing Naked Bible withheld behavior.
9. [x] Naked Bible verification fixture results are preserved; existing tests
   pass unchanged; CI uses synthetic deterministic text.
10. [x] Extraction/validation never marks records reviewed or publication
    eligible; no public artifacts changed; `git diff --check` passes.

## Reproduction commands

```sh
.venv/bin/python tools/validate.py framework/
.venv/bin/python -m pytest -q tests/test_podcast_research_pri5.py
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri5.py tests/test_podcast_research_pri4.py \
  tests/test_podcast_research_pri3.py tests/test_podcast_research_pri2.py \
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
mkdir -p .bhf-benchmark-evidence/pri5
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri5/research-integrity \
  --database .bhf-benchmark-evidence/pri5/ckl-integrity.sqlite
.venv/bin/python tools/naked_bible_research.py validate
.venv/bin/python tools/naked_bible_research.py report
.venv/bin/python tools/naked_bible_research.py export-public \
  --output .bhf-benchmark-evidence/pri5/naked_bible_public.json
cmp bhf_web/data/naked_bible_public.json \
  .bhf-benchmark-evidence/pri5/naked_bible_public.json
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python tools/naked_bible_public_beta.py verify  # expected exit 1 without private cache
git diff --check
```
