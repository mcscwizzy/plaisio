# PRI7 implementation report - private, local-only PLAISIO Research Console

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft.

This phase adds the private, local-only PLAISIO Research Console under
`tools/research_console/`. It provides the core operator and human-reviewer
workflow for synthetic podcast research ingestion, worker prompt generation,
proposal ingestion, editorial review, rights decisions, publication artifact
generation and verification, prompt template management, and private state
backup/restore. All business logic is reused from PRI2-PRI6 services,
principally `ResearchBackend`, `PodcastQueueService`, `RightsService`,
`EditorialReviewService`, `PublicationService`, and the shared prompt/backup
services. The console is a thin FastAPI/Jinja2/SQLite presentation layer and
does not duplicate those services.

It does not begin PRI8 GitHub automation, ingest real podcast transcripts,
publish real research, change CKL scholarship or Naked Bible artifacts, expose
the console publicly, merge, or promote to `master`. Every demonstration and
test uses synthetic fixtures and temporary or ignored private state.

## Changed and added files

- `tools/research_console/__init__.py`, `__main__.py`: package entry point.
- `tools/research_console/server.py`: local entry point, loopback bind guard,
  `--demo`, `--rebuild-demo`, `--state-dir`, `--registry`, `--operator-token`,
  and `--reviewer-token` options. Prints the local URL and both tokens.
- `tools/research_console/config.py`: private state/registry/backup path
  resolution, local token/signing-secret handling, demo marker handling,
  loopback host validation, and default `127.0.0.1:8790`.
- `tools/research_console/security.py`: signed local session cookies, role
  separation, CSRF token handling, same-origin checks, and rejection of
  credential-like fields.
- `tools/research_console/store.py`: append-only `console.sqlite` audit store
  with SQLite triggers that reject updates and deletes.
- `tools/research_console/adapters.py`: adapter capability display and honest
  health reporting; no credentials captured and no unsupported worker start.
- `tools/research_console/backups.py`: private state inventory, SQLite online
  backup, SHA-256 manifest verification, pre-restore backup, restore, and
  transcript-cache exclusion by default. Tokens and signing secret are never
  included in backups.
- `tools/research_console/service.py`: `ConsoleService` adapting
  `ResearchBackend`, `PodcastQueueService`, backup and prompt/registry services
  to page views and validated form handlers.
- `tools/research_console/demo.py` and `tools/research_console/demo_data/`:
  isolated synthetic demonstration workspace with three synthetic sources, ten
  episodes, ten jobs across all eight queue states, active sessions, review
  observations, a duplicate/conflict group, prompt templates, and private state.
- `tools/research_console/app.py`: FastAPI application, authentication guard,
  CSRF/origin protection, security headers, form routes, and error rendering.
- `tools/research_console/templates/`: Jinja2 templates for login, error, base
  layout, and all eleven primary pages: Overview, Podcast Registry, Episodes,
  Job Queue, Worker Manager, Editorial Review, Research Quality, Rights
  Management, Publication, Prompt Manager, and Settings.
- `tools/research_console/static/console.css` and `console.js`: shared PLAISIO
  green/gold visual tokens, responsive layout, keyboard focus styling, copy
  prompt button, confirmation checkbox gating, and loading-state forms.
- `tests/test_podcast_research_pri7.py`: 19 PRI7 acceptance tests covering
  auth/CSRF/origin/permission separation, demo isolation, packaging exclusion,
  the full synthetic console workflow, interruption/continuation/budget,
  expired-lease recovery, queue controls, observation editing/stale approvals,
  editorial dispositions and batch review, quality reporting, rights revocation
  and eligibility blocking, deterministic publication/verification/tamper
  failure/rollback, prompt template lifecycle, credential rejection, backup and
  restore consistency, and append-only audit behavior.
- `tests/playwright/test_research_console.py`: 4 Playwright Chromium tests
  covering login/error feedback, keyboard navigation, all primary pages with
  desktop/mobile screenshots, responsive overflow checks, UI enqueue/prompt
  copy/interruption/continuation/ingest/idempotency, queue controls, prompt
  version/activation/rollback, settings/backups, observation editing and
  revision comparison, approval confirmation, rights decisions/revocation, and
  publication generation/verification/tamper failure.
- `docs/screenshots/research-console/`: 11 desktop (1440x900) and 11 mobile
  (390x844) screenshots of every primary console page.
- Documentation updates: this report,
  `docs/podcast-ingestion-roadmap.md`, `docs/podcast-ingestion-architecture.md`,
  and `docs/README.md`.

## Application architecture

- **Stack:** Python FastAPI, Jinja2 templates, SQLite, and lightweight
  JavaScript/CSS with no frontend build step.
- **Default bind:** `127.0.0.1:8790`. Non-loopback binding requires an explicit
  `--allow-non-loopback` flag; the default is loopback only.
- **Private state:** default ignored state root `.bhf-data/podcast-research`
  (override with `--state-dir` or `BHF_RESEARCH_CONSOLE_STATE_DIR`). The console
  audit database is `console.sqlite`; queue and review state use the existing
  `queue.sqlite` and `review.sqlite`; prompts, inbox, checkpoints, private draft
  registry, settings, publication output, and backups stay under the same
  isolated state root. No console state is placed in `framework/`, `bhf_web/`,
  `bhf_agent/`, `docs/`, `tests/`, or public artifacts.
- **Reuse:** `ConsoleService` builds a `ResearchBackend` and
  `PodcastQueueService` per operation and delegates all queue, review, rights,
  eligibility, publication, prompt, registry, and integrity work to PRI2-PRI6.
  Queue and review databases are not modified outside those services.
- **Visual design:** PLAISIO parchment, olive, ink, and antique-gold palette;
  shared type conventions; responsive grids; tables that scroll inside their
  container on small screens; visible keyboard focus; skip link; labeled forms;
  live status messages; and honest error pages.
- **Packaging boundary:** console code lives under `tools/research_console/`,
  which is excluded by the existing `tools/**` rule in `.vercelignore` and is
  not included by setuptools package discovery. Public runtime modules under
  `bhf_web/`, `bhf_agent/`, and `framework/` contain no import or reference to
  the console. PRI7 tests enforce these exclusions.

## Implemented pages

1. **Overview:** live counts from the private queue, review, and console SQLite
   stores and private draft registry; job state counts; active worker sessions;
   review backlog; errors; recent console actions; no transcript bodies loaded.
2. **Podcast Registry:** private draft source configuration for official
   websites, RSS feeds, metadata, official hosts, attribution, quotation policy,
   source-link requirement, and source policies. The tracked source registry is
   read-only and never edited; private draft edits are validated and revisioned.
3. **Episodes:** search and filters by source, normalization, job status, and
   review state; discovery, acquisition, normalization, transcript, coverage,
   and review status; inspect a selected episode; select normalized episodes and
   start a research batch.
4. **Job Queue:** list and filter jobs; inspect individual jobs, episodes,
   sessions, and errors; enqueue; pause, resume, retry, recover expired leases,
   and cancel with confirmation; every action delegates to valid PRI4 queue
   transitions and writes audit events.
5. **Worker Manager:** select a job; generate a self-contained prompt; copy the
   prompt with a Copy Prompt action; view session budget, assignment progress,
   sessions, remaining work, and adapter capabilities; inspect inbox proposal
   files; detect and ingest proposals through `PodcastQueueService`; generate a
   separate continuation prompt after interruption or recovery with explicit
   confirmation. No worker CLI is invoked automatically, and provider limits
   are never bypassed.
6. **Editorial Review:** observation list and filters; observation inspection
   with provenance, source locators, speaker, Scripture relationships, automated
   grounding, review history, and revision comparison; edit validation; named
   human approval, rejection, changes requested, and withholding; explicit
   grounding, duplicate, and conflict dispositions; explicit batch review with
   per-observation preconditions; stale approvals block publication.
7. **Research Quality:** duplicate candidate and conflict groups, grounding
   issues, invalid references, missing provenance, and incomplete chunk
   coverage computed from the PRI5/PRI6 reports and live validation.
8. **Rights Management:** independent acquisition, processing, quotation, and
   publication decisions with scope, evidence reference, decision date, human
   identity, notes, episode-scoped overrides, append-only history, and explicit
   revocation. Current publication rights block publication eligibility.
9. **Publication:** eligibility checks and blocking reason codes for every
   observation; channel selection; artifact preview; deterministic generation
   only when at least one observation is eligible and with explicit
   confirmation; verification against a fresh deterministic rebuild; tamper
   detection; and rollback to the previous private output backup.
10. **Prompt Manager:** list and select versioned research templates; view
    content, hashes, history, and jobs using the template; compare versions;
    create inactive versions; activate with confirmation; roll back to a prior
    version. Existing jobs keep their recorded template version and hash.
11. **Settings:** worker defaults, batch size, session work budget, max
    attempts, local storage information, adapter capability table (Freebuff,
    inbox, and fake supported; future Codex, Claude, and local adapters declared
    unsupported and unable to start jobs), credential rejection, private state
    backup creation/verification/restore, and recent console audit actions.

## Security and usability behavior

- Anonymous requests redirect to login. State-changing operations require a
  signed local session cookie (`HttpOnly`, `SameSite=Strict`) plus a
  session-bound CSRF token and same-origin `Origin` or `Referer`.
- Operator and reviewer tokens have separate permissions. Operator actions
  cover queue, worker, registry, prompts, settings, and backups. Reviewer
  actions cover editorial review, rights, and publication. Cross-role POST
  requests fail with `PERMISSION_DENIED`.
- Human-only approval enforcement is inherited from PRI6. Reserved automated or
  AI-like identities are rejected. Approval requires explicit grounding and
  duplicate/conflict dispositions where the observation requires them.
- Destructive actions, approvals, rights decisions, publication generation,
  template activation/rollback, and backup restore require explicit
  confirmation. The confirm checkbox enables the submit button through
  JavaScript; the server also rejects missing confirmation.
- Automated worker and grounding actions never appear as human approval.
  Reviewer identity and timestamps are recorded with decisions.
- Clear field labels, accessible names, skip link, keyboard focusable
  navigation, visible focus rings, loading labels (`Working…`), status roles,
  error banners with stable codes, and empty states are used throughout.
- No fabricated statistics or placeholder controls are shown. Unsupported
  adapters display honest capability flags and cannot start jobs. No provider
  credentials are accepted or stored.

## Screenshots

All screenshots were captured through the running isolated synthetic demo
server with Playwright Chromium at 1440x900 (desktop) and 390x844 (mobile).
Operator pages show operator controls; Editorial Review, Research Quality,
Rights Management, and Publication were captured with the reviewer session so
human-review controls are visible. Every screenshot was visually inspected.
The inspection found and fixed two mobile issues: the primary navigation now
wraps instead of clipping, long hint tokens wrap, and data tables scroll inside
their container at readable widths.

Preview:

![Overview desktop](screenshots/research-console/pri7-desktop-overview.png)

![Overview mobile](screenshots/research-console/pri7-mobile-overview.png)

Full screenshot set:

| Page | Desktop (1440x900) | Mobile (390x844) |
|---|---|---|
| Overview | [desktop](screenshots/research-console/pri7-desktop-overview.png) | [mobile](screenshots/research-console/pri7-mobile-overview.png) |
| Podcast Registry | [desktop](screenshots/research-console/pri7-desktop-registry.png) | [mobile](screenshots/research-console/pri7-mobile-registry.png) |
| Episodes | [desktop](screenshots/research-console/pri7-desktop-episodes.png) | [mobile](screenshots/research-console/pri7-mobile-episodes.png) |
| Job Queue | [desktop](screenshots/research-console/pri7-desktop-queue.png) | [mobile](screenshots/research-console/pri7-mobile-queue.png) |
| Worker Manager | [desktop](screenshots/research-console/pri7-desktop-worker.png) | [mobile](screenshots/research-console/pri7-mobile-worker.png) |
| Editorial Review | [desktop](screenshots/research-console/pri7-desktop-review.png) | [mobile](screenshots/research-console/pri7-mobile-review.png) |
| Research Quality | [desktop](screenshots/research-console/pri7-desktop-quality.png) | [mobile](screenshots/research-console/pri7-mobile-quality.png) |
| Rights Management | [desktop](screenshots/research-console/pri7-desktop-rights.png) | [mobile](screenshots/research-console/pri7-mobile-rights.png) |
| Publication | [desktop](screenshots/research-console/pri7-desktop-publication.png) | [mobile](screenshots/research-console/pri7-mobile-publication.png) |
| Prompt Manager | [desktop](screenshots/research-console/pri7-desktop-prompts.png) | [mobile](screenshots/research-console/pri7-mobile-prompts.png) |
| Settings | [desktop](screenshots/research-console/pri7-desktop-settings.png) | [mobile](screenshots/research-console/pri7-mobile-settings.png) |

## Local startup and operation

From the repository root (or this worktree when inspecting the draft PR):

```sh
.venv/bin/python -m tools.research_console.server --demo
```

Open:

```text
http://127.0.0.1:8790/
```

On first start with `--demo`, the console builds the isolated synthetic
demonstration workspace, marks it with a synthetic demo banner, and prints both
local tokens. Keep the tokens private; they are stored under the private
console state directory and are never committed or included in backups. Use the
operator token for queue, worker, registry, prompt, settings, and backup actions
and the reviewer token for editorial review, rights, and publication actions.

Useful options:

```sh
# Use a separate private state directory
.venv/bin/python -m tools.research_console.server --demo --state-dir /path/to/private/state

# Rebuild the synthetic demo workspace from bundled fixtures
.venv/bin/python -m tools.research_console.server --demo --rebuild-demo

# Override local tokens for a local run (avoid shell history exposure in shared sessions)
.venv/bin/python -m tools.research_console.server --demo \
  --operator-token "$LOCAL_OPERATOR_TOKEN" \
  --reviewer-token "$LOCAL_REVIEWER_TOKEN"
```

The demo builder refuses to overwrite an existing private state root that has
non-demo queue data unless `--rebuild-demo` is passed explicitly. The console is
for local loopback use only. Stop the server with `Ctrl+C`; private state
remains under the ignored state root. Backups and restore are available from
Settings. Do not commit the state root, tokens, backups, transcripts, or
publication output.

### Operator-attended Freebuff workflow in the console

1. Open **Episodes**, filter to normalized episodes, select one or more episodes
   from a source, choose the adapter and template, and start a research batch.
2. The console opens **Worker Manager** for the new job. Generate the prompt.
3. Select **Copy Prompt** and paste it into a manual Freebuff session. The
   console never starts Freebuff, never assumes undocumented CLI flags, and
   never chains sessions automatically.
4. Let the session write atomic JSON proposal files to the job inbox.
5. In **Worker Manager**, inspect the proposal inbox and select **Detect and
   ingest proposals**. Accepted proposals are synchronized into Editorial
   Review; duplicates are reported idempotently; partial or invalid files are
   quarantined/rejected with structured counts.
6. Inspect remaining work. If the session was interrupted, generate a separate
   continuation prompt with explicit confirmation; only unfinished episodes are
   assigned.
7. Use **Job Queue** to recover expired leases when needed, and use **Editorial
   Review**, **Rights Management**, and **Publication** for the human review,
   rights, and publication stages.

## Verification and acceptance evidence

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest -q tests/test_podcast_research_pri7.py` | `19 passed` |
| PRI2-PRI7 Python suite (`tests/test_podcast_research_pri2.py` through `tests/test_podcast_research_pri7.py`) | `156 passed` |
| Playwright Chromium (`BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 .venv/bin/python -m pytest -q tests/playwright/test_research_console.py`) | `4 passed`; 22 screenshots captured and inspected |
| Targeted research regression suite (`tests/test_naked_bible_*.py`, unified research, research trails/category coverage, Narrative Explorer API, CKP4/CKP5, release path sanitization, Vercel packaging) | `175 passed, 1 skipped` |
| `.venv/bin/python tools/validate.py framework/` | `OK — 94 module(s) valid.` |
| `.venv/bin/python tools/podcast_research.py fixtures validate` | `valid: true`, zero errors (includes PRI2-PRI6 fixture checks) |
| `.venv/bin/python scripts/check_research_integrity.py --artifacts .bhf-benchmark-evidence/pri7/research-integrity --database .bhf-benchmark-evidence/pri7/ckl-integrity.sqlite` | `tests=7 failures=0 skipped=1`; expected skip is private local transcript cache for Naked Bible beta verify |
| `.venv/bin/python scripts/validate_naked_bible_artifacts.py` | `valid: true`, zero errors |
| `.venv/bin/python tools/naked_bible_research.py validate` | `valid: true`, 479 unique episode IDs, 610 draft observations, 0 approved/publication-eligible |
| Packaging exclusion checks | `tests/test_podcast_research_pri7.py::test_state_and_runtime_are_excluded_from_public_packaging` passes; `tests/test_vercel_packaging.py` and release path sanitization tests pass; no console import in public runtime; `tools/**` excluded in `.vercelignore`; setuptools package discovery excludes console |
| `git diff --check` | clean |

### Acceptance checklist (roadmap PRI7)

1. [x] Default host is `127.0.0.1`; non-loopback bind requires an explicit flag;
   state-changing requests require the local session and CSRF/origin checks.
2. [x] Overview shows real counts from private SQLite state for three synthetic
   sources, ten jobs across all eight queue states, active sessions, review
   backlog, and errors without loading transcripts.
3. [x] Queue controls change state only through valid transitions; each action
   writes audit events; confirmation is required for destructive actions.
4. [x] Console worker workflow creates prompts for unfinished episodes only,
   ingests atomic proposals, recovers expired leases, continues interrupted work
   without duplicating completed episodes, and keeps the Freebuff adapter
   operator-attended.
5. [x] Prompt templates are versioned and hashed; activation and rollback
   require confirmation; historical jobs retain their template version and hash.
6. [x] Observation edits reject invalid Scripture references, locators,
   speakers, evidence, and AI disclosures; valid edits create immutable
   revisions and stale approvals; provenance and locators are displayed.
7. [x] Quality page identifies duplicate/conflict candidates, grounding issues,
   missing provenance, and incomplete coverage; rights and publication pages
   show stable blocking reason codes.
8. [x] Publication generation is deterministic, writes only to explicit private
   output paths, fails closed with no eligible observations, detects tampering
   during verification, and supports rollback; no private data is written to
   public artifacts.
9. [x] Settings lists supported and unsupported adapters with capability flags;
   unsupported adapters cannot start jobs; credential-like fields are rejected
   and no credentials are stored.
10. [x] Backup and restore preserve queue, checkpoints, review decisions, rights,
    prompt versions, and proposals; checksum verification and restore
    confirmation are enforced; restore creates a pre-restore backup; transcript
    cache is excluded by default; tokens/signing secret remain outside backups.
11. [x] Console storage is separate from CKL, study databases, and public
    artifacts; public runtime has no console import; packaging checks pass;
    `git diff --check` passes.

## Limitations and deferred work

- The operator-attended real Freebuff smoke test remains outstanding from PRI6.
  PRI7 tests use only synthetic fixtures, the deterministic fake worker, and
  temporary state. No real Freebuff session was automated, and no provider
  usage or authentication limit was bypassed. Before a real podcast pilot, an
  operator must run the documented attended Freebuff workflow with a real
  session and confirm that its proposal files ingest through the same queue and
  review contracts.
- PRI8 has not started. GitHub automation (authorized branch/commit/draft PR
  actions), hardened operational runbooks, widowed worker process handling, and
  expanded security/deployment acceptance are deferred to PRI8.
- The console uses local token authentication with two roles; it is not an
  internet-facing multi-user service. It binds to loopback by default and must
  not be exposed publicly. Security headers, `no-store` caching, path
  restrictions, CSRF, and origin checks provide baseline local protection now;
  expanded security acceptance belongs to PRI8.
- Adapter support for Codex, Claude, and local models is capability display
  only. Those adapters are declared unsupported and cannot start jobs; only
  Freebuff, inbox, and the synthetic fake adapter are supported for local
  testing.
- Publication artifacts remain private local files under the chosen output
  directory. This phase does not deploy or publish them to any public runtime,
  and it does not edit CKL scholarship or Naked Bible data.
- The synthetic demo workspace uses bundled synthetic fixtures only. It is
  clearly marked in the UI and in private demo metadata. It must not be
  presented as real research or real scholarly approval.
- Restore was verified through the running local app with the isolated SQLite
  files and JSON state. For routine operator use, stop the console before
  restoring a backup if another process may hold the private databases open.

## Reproduction commands

```sh
# PRI7 and PRI2-PRI7 Python tests
.venv/bin/python -m pytest -q tests/test_podcast_research_pri7.py
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri2.py tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri4.py tests/test_podcast_research_pri5.py \
  tests/test_podcast_research_pri6.py tests/test_podcast_research_pri7.py

# Playwright coverage and screenshot capture
BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 \
.venv/bin/python -m pytest -q tests/playwright/test_research_console.py

# Targeted research regressions
.venv/bin/python -m pytest -q \
  tests/test_naked_bible_*.py tests/test_unified_research.py \
  tests/test_unified_research_route.py tests/test_research_trails.py \
  tests/test_research_category_coverage.py \
  tests/test_narrative_explorer_api.py tests/test_ckp4_research_index.py \
  tests/test_ckp5_storage_and_scripture.py \
  tests/test_release_path_sanitization.py tests/test_vercel_packaging.py

# Framework, fixture, integrity, and artifact validation
.venv/bin/python tools/validate.py framework/
.venv/bin/python tools/podcast_research.py fixtures validate
mkdir -p .bhf-benchmark-evidence/pri7
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri7/research-integrity \
  --database .bhf-benchmark-evidence/pri7/ckl-integrity.sqlite
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python tools/naked_bible_research.py validate

# Start the isolated synthetic demo console for manual owner inspection
.venv/bin/python -m tools.research_console.server --demo
# Open http://127.0.0.1:8790/ and use the local tokens printed at startup.

git diff --check
```
