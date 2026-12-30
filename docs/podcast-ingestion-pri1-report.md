# PLAISIO Podcast Research Ingestion Framework PRI1 report

Status: PRI1 investigation and architecture phase complete. No PRI2 work, no
transcript acquisition, no research ingestion, no scholarly content change, no
production behavior change, and no CI gate change occurred.

## Deliverables

- [Podcast ingestion architecture](podcast-ingestion-architecture.md)
- [Podcast ingestion data contract](podcast-ingestion-data-contract.md)
- [Podcast ingestion roadmap](podcast-ingestion-roadmap.md)
- This PRI1 report

## Worktree and isolation

- Base: `origin/preview` at
  `ab08edad8cbbfb540f4e53440b35f15854d521ef` (merged PR #141, CKP5 and CKL
  performance scalability).
- Branch: `feature/podcast-research-ingestion`.
- Worktree: `../plaisio-podcast-ingestion`.
- Existing worktrees were not modified. The main checkout, CI regression,
  CKL performance, reader accessibility, release blocker, research, and
  translation worktrees were left alone.
- Isolated virtual environment: `.venv` in the new worktree, Python 3.13.15,
  dependencies from the current `pyproject.toml` `[dev]` extra.
- Isolated state and runtime environment used for checks:
  - `BHF_DATA_DIR=$PWD/.bhf-data/pri1`
  - `BHF_STUDY_DB_PATH=$PWD/.bhf-data/pri1/study.sqlite`
  - `BHF_CKL_DATABASE_PATH=$PWD/.bhf-data/pri1/ckl.sqlite`
  - `BHF_PODCAST_STATE_DIR=$PWD/.bhf-data/podcast-research/pri1`
  - `TMPDIR=$PWD/.bhf-data/pri1/tmp`
- No public server was started, so no port was bound. The proposed local
  Research Console default is loopback port `8790`, separate from the public
  PLAISIO server. Its database and state are proposed to live under an ignored
  local state root, not in the public deployment.
- Temporary research files and generated artifacts stay under ignored
  `.bhf-data/`. No generated database or private research output was committed.

## Infrastructure audit

Files and areas inspected:

- `AGENTS.md`, `README.md`, `docs/README.md`, `docs/architecture.md`,
  `docs/bhf-data-retention.md`, `GOVERNANCE.md`, `LICENSE-CONTENT`.
- `tools/naked_bible_research.py`, `tools/naked_bible_batch_runner.py`,
  `tools/naked_bible_verification.py`, `tools/naked_bible_reconciliation.py`,
  `tools/naked_bible_consolidation.py`, `tools/naked_bible_public_beta.py`,
  `tools/naked_bible_community_beta.py`, `tools/prompts/naked_bible_substantive_inspection.md`.
- `bhf_web/services/naked_bible.py`,
  `bhf_web/services/naked_bible_editorial_preview.py`,
  `bhf_web/services/unified_research.py`,
  `bhf_web/services/narrative_explorer.py`,
  `bhf_web/services/research_subjects.py`,
  `bhf_web/services/research_trails.py`,
  `bhf_web/services/companion_context.py`, `bhf_web/routes/naked_bible.py`,
  `bhf_web/routes/unified_research.py`, `bhf_web/app.py`, `bhf_web/runtime.py`,
  `bhf_web/security.py`.
- `bhf_agent/presentation/narrative_explorer.py` and the Naked Bible-related
  frontend branches in `bhf_web/static/narrative-explorer.js`,
  `bhf_web/static/unified-research-library.js`,
  `bhf_web/static/study-companion.js`, and `bhf_web/templates/index.html`.
- `framework/research/naked_bible/archive.json` and the three
  `bhf_web/data/naked_bible_*.json` artifacts.
- `docs/naked-bible-research-rights-and-retrieval.md`, the Naked Bible public
  beta and community beta reports and audits, Narrative Explorer evidence
  contract, editorial preview and research trail tests.
- CKP1-CKP5 reports, including the synthetic podcast growth scenario and
  Vercel package audit.
- `vercel.json`, `.vercelignore`, `MANIFEST.in`, `pyproject.toml`,
  `scripts/check_research_integrity.py`, `scripts/validate_naked_bible_artifacts.py`,
  `.github/workflows/validate.yml`, and related tests.

### Current baseline

| Item | Observed value |
|---|---|
| Naked Bible archive | 479 episodes, 610 draft observations, 2,351 Scripture relationships. Archive file is 8,217,131 bytes (about 7.84 MiB). |
| Formal public projection | 479 episodes, 0 reviewed observations. |
| Public beta and community beta | 610 observations, 0 placeholders, 20 trails. Both files are 3,544,203 bytes and byte-identical. |
| Review/eligibility | All 610 observations are `draft`; 95 have `publication_status: withheld`; 0 reviewed or publication eligible. |
| Rights | `rights_reuse_status: transcript_reuse_not_verified`; 479 episodes are rights blockers with `transcript_redistribution_rights: unknown`. |
| Metadata | 1 verified, 478 partially verified; 471 episodes with transcript links, 8 without; 1 accessible transcript in the local cache per audit metadata. |
| Current public data footprint | Public JSON total 7,330,846 bytes (6.99 MiB) of a 216.36 MiB local static Vercel staged subtotal; generated CKL (61.99 MiB) and Tyndale (21.46 MiB) plus compressed lexicon seed (71.24 MiB) dominate the package. |
| CKP5 synthetic podcast growth | 610 to 6,100 observations: warm podcast filter 0.318 ms p95, warm text 15.799 ms p95, peak RSS 175.66 MB, zero errors, CKL fixed at 1x. |
| CKP5 Vercel headroom | 283.64 MiB below 500 MiB headline; 183.64 MiB below 80% safety ceiling; historical stricter 225 MB enforced limit was observed in earlier previews and remains a documented risk. |

### Reusable components and gaps

Reusable: canonical Scripture parsing and normalization; stable identity and
source fingerprinting; independent status dimensions; reconciliation merge that
preserves human review state; atomic JSON save with `.bak`; bounded batch lock,
exception queue, dry-run, retry, temporary directory, interrupt recovery and
local Git checkpoint mechanics; source-grounding verification; deterministic
public beta audit, verbatim overlap suppression, disclosure and projection;
editorial preview runtime gating; dataset-versioned Research Library index and
reference span index; file-stamp-keyed bounded caches; shared subject
classification; source-local failure isolation; Naked Bible read-only runtime
projections.

Hardcoded Naked Bible assumptions found: archive URL and host allowlist, title
regex, `nbp-` ID prefix, single collection paths and state directories, one
episode-centric schema without series/season/publisher/host model, one global
rights field, `naked_bible` Narrative Explorer domain and navigation kind,
`naked_bible_podcast` source IDs and labels, single-source Research Trails
snapshot, Codex-specific batch runner command/prompt/schema, PDF page-only
locators, source-specific public beta paths and disclosures, explicit Vercel
and `MANIFEST.in` Naked Bible file lists, and Naked Bible-only integrity checks.

Gaps: no universal registry; no multiple-source namespace or RSS/season model;
no four-way rights decisions; no persistent queue, leases, per-episode history,
pause/resume/retry/cancel or recovery UI; no model-independent worker adapter;
no timestamp locators; no cross-source duplicate detection; no generic public
artifact/dataset manifest; no multi-source packaging guard; no local-only
research operations application.

Full findings and mapping are in the
[architecture document](podcast-ingestion-architecture.md). Synthetic schema
examples are in the [data contract](podcast-ingestion-data-contract.md).

## Freebuff CLI investigation

Method: inspected the locally installed Freebuff CLI version `0.2.39` using its
documented `--help`, `login --help`, and `doctor --help` output, and inspected
the installed npm package README and package metadata. Web documentation was
not available during this phase, so no online claim is made.

Observed documented interface:

- Commands: `login`, `doctor`, `/import`.
- Options: `-v/--version`, `--continue [conversation-id]`, `--cwd <directory>`,
  `--trust-agents`, `-h/--help`.
- `freebuff doctor` supports `--markdown`, `--ask`, `--json`, `--full-paths`,
  and `--verbose`. `--json` is a diagnostic report, not a research structured
  output mode.
- README documents installation and interactive use. It states no documented
  non-interactive prompt flag, no output schema flag, no timeout/session-budget
  flag, and no automatic session-chaining interface.
- The reported one-hour execution limit came from the task instructions. It is
  not stated in the inspected CLI help or README. The design treats it as an
  external safety constraint, not a documented CLI timeout option.

Design conclusions:

1. Primary worker path is an operator-attended Freebuff interactive session.
2. The controller owns a persistent SQLite queue, leases, checkpoints, session
   metadata, prompts, proposals, history, and error logs.
3. Session budget defaults to 45 minutes and is configurable only in 45-50
   minutes. The prompt instructs the worker to stop starting new episodes at an
   internal cutoff and finish the current checkpoint.
4. Structured proposals are atomic JSON files in a private inbox. The controller
   validates files and ignores terminal conversation text.
5. Manual resume generates a self-contained prompt from state and checkpoints
   and does not rely on prior conversation history. `--continue` is optional.
6. Automatic chaining remains disabled unless an officially documented
   capability exists and is explicitly enabled. No authentication simulation and
   no usage-limit bypass.

## PLAISIO Research Console decision

The Research Console is added as a formal PRI7-PRI8 deliverable. It is a
private, local-only FastAPI + SQLite + lightweight frontend application using
PLAISIO design tokens where practical. It binds to `127.0.0.1` by default on a
separate port, keeps its database/state/credentials/transcripts/workers separate
from the public deployment, and is excluded from Vercel, wheel, sdist, and
public Docker runtime inputs. It includes the dashboard, registry and episode
discovery, queue progress, worker orchestration and controls, versioned prompt
templates, structured observation editor with provenance and Scripture
validation, duplicate and quality reporting, editorial review, rights and
publication eligibility, validated artifact generation, explicitly authorized
Git branch/commit/draft PR actions, configurable future model adapters, and
local backup/recovery. It never merges, never pushes to protected `preview` or
`master`, and never deploys production.

## Roadmap revision

The roadmap now has ten phases:

1. PRI1 audit and architecture.
2. PRI2 registry, schemas, validators, Naked Bible compatibility adapter.
3. PRI3 discovery, metadata verification, authorized acquisition, transcript
   normalization.
4. PRI4 persistent queue, Freebuff-first worker orchestration, versioned prompt
   templates, checkpoint recovery.
5. PRI5 model-independent research extraction and validation (Scripture,
   classification, duplicates, grounding).
6. PRI6 editorial review, rights verification, publication artifact backend.
7. PRI7 Research Console core local-only application.
8. PRI8 Research Console security, authorized Git workflow, deployment
   exclusion, backup/recovery acceptance, future model adapter expansion.
9. PRI9 source-independent runtime adapters, CKP1-CKP5 protection, scale,
   packaging, offline/PWA acceptance.
10. PRI10 Forgotten Jesus and BEMA Discipleship onboarding pilots after the
    Console and all gates are ready.

Worker orchestration is before research extraction. The Console is before the
Forgotten Jesus and BEMA pilots. Measurable criteria for every later phase are
in the [roadmap](podcast-ingestion-roadmap.md).

## Checks run

Run from the isolated worktree with the isolated `.venv` and state variables
listed above.

| Check | Result |
|---|---|
| `python tools/validate.py framework/` | Passed: `OK - 94 module(s) valid.` |
| `python tools/naked_bible_research.py validate` | Passed: `valid: true`, 479 episodes, 610 observations, 0 reviewed/eligible. |
| `python tools/naked_bible_research.py report` | Passed, exit 0. Matches the baseline above. |
| `python scripts/validate_naked_bible_artifacts.py` | Passed: `valid: true`; public beta validation, community beta equality, audit equality, and coverage report checks pass. |
| `python tools/naked_bible_public_beta.py verify` | Exited 1 because the committed deterministic rebuild requires the private local `plaisio-source-cache/text` transcript cache, which is not committed. This is the documented skip condition in `scripts/check_research_integrity.py`. Committed artifact validation passed separately. No repository files changed. |
| Targeted pytest set | `166 passed, 1 skipped, 1 warning in 22.82s`. Set: `test_naked_bible_research.py`, `test_naked_bible_batch_runner.py`, `test_naked_bible_verification.py`, `test_naked_bible_reconciliation.py`, `test_naked_bible_consolidation.py`, `test_naked_bible_public_beta.py`, `test_naked_bible_public_projection.py`, `test_naked_bible_editorial_preview.py`, `test_unified_research.py`, `test_unified_research_route.py`, `test_research_trails.py`, `test_research_category_coverage.py`, `test_narrative_explorer_api.py`, `test_ckp4_research_index.py`, `test_ckp5_storage_and_scripture.py`. |
| `git diff --check` | Passed before commit. |

Not run: full Playwright/Selenium/WebKit browser suites, full Docker build,
production release gate, CKL corpus rebuild, or hosted Vercel measurement.
These were not required for documentation-only PRI1 changes and no runtime
behavior changed. Full CKL integrity validation was not run because no CKL
content changed; `tools/validate.py framework/` passed.

## Explicit non-actions

- No new podcast transcripts or audio were acquired.
- No real research was ingested and no archive or public data changed.
- No scholarly content, CKL JSON, NE-9C, or NE-10 records changed.
- No production behavior, route, service, public artifact, or deployment
  configuration changed.
- No PRI2 implementation started.
- No CI gate was weakened, skipped, or changed.
- No merge or promotion to `master` occurred.
- No Research Console code was implemented.

## Open decisions and risks

- PRI2 paths for registry/schema and shared orchestration modules.
- PRI7 final console module path, default port, and session-token storage.
- Hosted Vercel function size and stricter historical 225 MB limit need
  authorized build-log confirmation before public podcast artifacts grow.
- Freebuff non-interactive/structured-output behavior must be re-checked against
  official docs before enabling automatic chaining.
- Rights decisions for Forgotten Jesus and BEMA Discipleship must be recorded
  before PRI10 can publish transcript-derived observations.
