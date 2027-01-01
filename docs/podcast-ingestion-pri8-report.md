# PRI8 implementation report - Research Console security, authorized Git workflow, deployment exclusion, and operational hardening

Status: implemented for review on the existing draft PR to `preview` from
worktree `plaisio-podcast-ingestion`, branch `feature/podcast-research-ingestion`
(draft PR #143). The PR remains draft. PRI9 was implemented later; see the
[PRI9 report](podcast-ingestion-pri9-report.md).

This phase hardens the private, local-only Research Console under
`tools/research_console/`. It adds request and path security guards, an
explicitly authorized local Git publication workflow, honest Freebuff
operational states and recovery guidance, hardened backup/restore with dry-run
and rollback, and deployment boundary tests for Vercel, Docker, wheels, and
distribution packages. No real podcast material was ingested, no real research
was published, no real GitHub action was performed, and no CKL scholarship or
Naked Bible artifact was changed.

The actual operator-attended Freebuff synthetic smoke test remains outstanding.
The console exposes the workflow and records an operator-attested status, but
the console never executes a real Freebuff session and the owner has not yet
recorded completion.

## Changed and added files

- `tools/research_console/security.py`: host/DNS-rebinding guard, request body
  size limit, hardened path/filename/symlink helpers, credential redaction
  helpers, operator `git` permission, and credential-field rejection.
- `tools/research_console/config.py`: isolated Git repository root, `git` and
  `gh` executable configuration with validation, and environment overrides.
- `tools/research_console/git_workflow.py`: `GitWorkflowService` for verified
  artifact selection, exact diff preview, dedicated branch/worktree creation,
  allowlisted staging, integrity checks, confirmed commit, confirmed feature
  branch push, confirmed draft PR targeting `preview`, and operation history.
- `tools/research_console/backups.py`: strict backup-relative paths, symlink
  rejection, dry-run validation, pre-restore backup, and automatic rollback on
  interrupted restore.
- `tools/research_console/service.py`: Git route delegation, backup dry-run
  form handling, metadata-only worker session log, worker state classifiers,
  assignment/recovery visibility, and synthetic smoke-test status/preparation.
- `tools/research_console/store.py`: redaction of audit actors and details.
- `tools/research_console/demo.py`: demo reset refuses non-demo state even on
  explicit `--rebuild-demo`, including forged demo markers over non-demo
  sources.
- `framework/research/podcasts/errors.py` and `validators.py`: new
  `PROPOSAL_AUTHORIZATION_FORBIDDEN` rejection so worker proposals cannot grant
  review, rights, or publication authorization.
- `tools/research_console/app.py`: request guard middleware, PLAISIO-style
  security headers, Git/smoke routes, backup dry-run and error handling, and
  the twelfth navigation page "Git Publication".
- `tools/research_console/templates/git.html`: Git publication candidate,
  verification/preview, diff, four separately confirmed action forms, and
  operation history page.
- `tools/research_console/templates/worker.html`, `settings.html`,
  `publication.html`: operational state/assignment/recovery/session-log/smoke
  panels, restore dry-run controls, and a Publication-to-Git link.
- `tools/research_console/static/console.css`: responsive navigation wrapping
  for twelve pages and existing console styling for new panels.
- `tools/research_console/server.py`: disabled access logging and added
  `--git-repo-root`, `--git-binary`, and `--gh-binary` options.
- `.vercelignore` and `.dockerignore`: explicit console and private state
  exclusions; `vercel.json` `excludeFiles` remains unchanged.
- `tests/test_podcast_research_pri8.py`: 11 PRI8 acceptance tests.
- `tests/playwright/test_research_console_pri8.py`: Playwright Chromium
  workflow test and screenshot capture.
- `tests/test_podcast_research_pri7.py` and
  `tests/playwright/test_research_console.py`: updated private output-directory
  paths and twelve-page navigation expectations.
- `docs/podcast-ingestion-operations-runbook.md`: operational runbook for
  start, stop, Git publication, Freebuff attendance, recovery, backup/restore,
  and deployment boundaries.
- `docs/screenshots/research-console/pri8-desktop-git.png`,
  `pri8-mobile-git.png`, `pri8-desktop-worker.png`,
  `pri8-mobile-worker.png`: visually inspected desktop/mobile screenshots of the
  new Git and operational workflows.

## 1. Security hardening

- **Local-only and Host validation:** the default bind remains
  `127.0.0.1:8790`; non-loopback binding still requires an explicit flag.
  `ConsoleRequestGuardMiddleware` validates the `Host` header against loopback
  names (`127.0.0.1`, `localhost`, `::1`), the configured host, and test-only
  local names. Foreign hosts, DNS-rebinding hostnames, embedded credentials, and
  wrong-port hosts return HTTP 421 `HOST_INVALID`.
- **Bounded requests:** requests over `1,000,000` bytes are rejected with HTTP
  413 `REQUEST_TOO_LARGE`, both from `Content-Length` and from streamed body
  bytes.
- **Security headers:** responses use the PLAISIO baseline: `nosniff`,
  `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`,
  `Permissions-Policy` including camera/microphone/geolocation/payment/usb,
  strict CSP with `object-src 'none'` and `frame-ancestors 'none'`, COOP/CORP,
  and `Cache-Control: no-store, private, max-age=0` with `Pragma: no-cache`.
- **Sessions and permissions:** signed local session cookies, CSRF tokens, and
  same-origin `Origin`/`Referer` checks remain required for every state-changing
  request. Operator has `view`, `worker`, and `git`; reviewer has `view`,
  `review`, `rights`, and `publication`. Operators cannot make human review
  decisions; reviewers cannot change Git publication state.
- **Path, filename, symlink, and upload safety:** relative paths reject
  traversal, absolute paths, control characters, and backslashes; filenames
  reject path separators and unsafe characters; path resolution rejects symlink
  escape. Publication output must stay under the private state root and may not
  traverse symlinks. Git targets may not be symlinks.
- **Credential and transcript hygiene:** all state-changing forms reject
  credential-like field names (`api_key`, passwords, secrets, tokens). Audit
  actors and details are recursively redacted for sensitive keys and
  credential-like values before `console.sqlite` insertion. Worker session logs
  are metadata-only. Server access logs are disabled so tokens and private paths
  are not logged. Git/PR commands receive no credentials and use existing local
  authentication.
- **Proposal authorization boundary:** worker proposal envelopes and
  observations cannot set review/rights/publication authorization fields or
  non-draft statuses; attempts fail validation with
  `PROPOSAL_AUTHORIZATION_FORBIDDEN` and are quarantined.
- **Demo reset safety:** `build_demo_workspace(..., rebuild=True)` refuses when
  non-demo state exists, even if a demo marker is present over non-demo queue
  or registry sources (`DEMO_STATE_NOT_EMPTY`). Existing files are preserved.
- **Untrusted HTML:** Jinja2 autoescaping renders registry/source text safely;
  tests confirm a `<script>` payload is escaped and not executed as markup.

## 2. Authorized GitHub publication workflow

The console's "Git Publication" page (`/git`) implements a fail-closed local
workflow:

1. **Select verified artifacts:** only private publication outputs that pass
   deterministic verification and current publication eligibility are shown as
   verified candidates. Missing, tampered, stale, or ineligible artifacts are
   blocked with clear reason codes.
2. **Preview exact changes:** `GitWorkflowService.preview()` verifies artifact
   and manifest hashes and current eligibility, compares target bytes with the
   tracked repository path, and shows exact allowlisted file entries and unified
   diff. Branch name, commit message, PR base (`preview`), draft status, and
   protected branches are displayed before confirmation.
3. **Allowlist:** only
   `bhf_web/data/podcast-publication/<source_id>/<source>.public.json` and
   `.manifest.json` may be staged. Private audit manifests, transcripts,
   credentials, demo records, backups, queue databases, normalized caches, and
   pending research paths are rejected. Artifact bytes are scanned for local
   tokens, state/root paths, and credential-like content.
4. **Dedicated branch/worktree:** creates an isolated worktree under the private
   state root `git-worktrees/` on a branch starting with
   `research-console/publication-`. Protected branches (`master`, `preview`,
   `main`) and invalid branch names are rejected.
5. **Staging and integrity checks:** only explicitly approved public artifact
   paths are written and staged with explicit path arguments. Worktree status is
   checked for disallowed or untracked files; `git diff --cached --check`
   failure blocks commit.
6. **Separately confirmed actions:** branch creation, commit, push, and draft PR
   each require an operator session, a named operator identity, explicit
   confirmation, and server-side revalidation. Push requires a previously
   successful commit; draft PR requires a previously successful push.
7. **Push and draft PR:** `git push -u origin <feature-branch>` uses the
   operator's existing local Git authentication. `gh pr create --base preview
   --head <branch> --draft` uses existing local GitHub authentication and must
   return a GitHub PR URL. The base is fixed to `preview`; merge and production
   promotion actions do not exist.
8. **Audit and display:** every attempt, including rejections, is recorded in
   `console.sqlite`. The page displays the PR URL, worktrees, and Git operation
   history with actor, branch, commit SHA, outcome, and summary.

All tool calls use argument arrays with `shell=False`; commit messages and PR
titles containing shell metacharacters are passed literally and never evaluated
by a shell. Tests use fake `git`/`gh` executables around an isolated local
repository and bare local origin; no real GitHub action or network push occurs.

## 3. Freebuff operational hardening

- **Operator-attended sessions preserved:** the console still generates
  self-contained prompts for manual Freebuff sessions and never claims
  unsupported headless flags, automatic chaining, or provider-limit bypass.
- **Honest worker states:** sessions classify as `completed`,
  `active_unverified`, `expired`, `paused_limit`, `interrupted`, or other
  stopped/pending states. A running job without an active session is explicitly
  `unverified`. Every worker state reports `execution_verified: false`; a
  session record is never treated as proof that an external process is running.
- **Assignment and recovery visibility:** Worker Manager shows the selected
  session's assigned episodes, statuses, attempts, last error, completed and
  remaining counts, expired-lease indicators, interrupted session count, and
  ordered recovery/continuation steps. Completed episodes are never reassigned
  in continuation sessions; continuation prompts contain unfinished episodes
  only and no prior conversation history.
- **Metadata-only log:** worker session events append to
  `<state>/logs/worker-sessions.jsonl` with job/session/adapter/budget/event
  metadata only; prompt text, transcript content, and secrets are excluded.
- **Synthetic Freebuff smoke workflow:** the Worker Manager exposes the
  documented synthetic smoke procedure. In the marked synthetic demo workspace,
  an operator can confirm preparation of one isolated synthetic
  `freebuff-interactive` job, copy the prompt, run Freebuff manually, ingest the
  synthetic-only proposal to confirm it remains draft/ineligible, and record an
  operator-attested outcome (`outstanding`, `in_progress`, or `completed` with a
  required note). The status file records
  `console_executed_attended_session: false`. Outside the marked demo workspace,
  preparation is refused; use the runbook's isolated CLI procedure.
- **Outstanding item:** actual operator-attended real Freebuff execution remains
  outstanding and must be recorded by the owner after a manual run.

## 4. Backup and recovery

- Backups consistently snapshot `queue.sqlite`, `review.sqlite`, and
  `console.sqlite` with SQLite online backup while jobs/sessions are active, and
  copy prompts, checkpoints, proposals/inbox, publication output, private
  registry, and other included private state under a SHA-256 manifest.
- Credentials (`session_tokens.json`, `session_secret.txt`) and normalized
  transcript caches are excluded by default; explicit transcript-cache inclusion
  remains available.
- Dry-run (`dry_run=yes`) validates checksums and returns the restore plan with
  no writes and no pre-restore backup. Normal restore requires explicit
  confirmation, creates a pre-restore backup, and automatically attempts
  rollback from it if restore is interrupted (`BACKUP_RESTORE_INTERRUPTED`,
  `rolled_back: true`).
- Corrupted backup content fails checksum verification and restore is rejected
  with `BACKUP_CHECKSUM_INVALID` before live state is touched. Symlink and
  unsafe backup paths are refused.

## 5. Deployment boundaries

- `.vercelignore` and `.dockerignore` explicitly exclude
  `tools/research_console/**` and `.bhf-data/podcast-research/**` in addition to
  existing `tools/**`/`.bhf-data/**` exclusions.
- `vercel.json` `functions["bhf_web/app.py"].excludeFiles` remains exactly
  `{.bhf-data/**,build/**}`, and `includeFiles` still includes only the existing
  public runtime resources; no console/state paths are included.
- `pyproject.toml` setuptools package discovery includes only `bhf_agent*`,
  `bhf_web*`, `framework.canonical_library*`, `framework.lexical*`, and
  `framework.commentary*`; `tools` and `research_console` are not packaged, and
  no console-only/GUI dependency was added. `MANIFEST.in` includes no console,
  private state, backup, or transcript paths. `requirements-gui.txt` remains
  excluded from Vercel and Docker.
- The Dockerfile still copies the filtered build context, builds the existing
  public CKL/lexical/commentary seed databases, and runs
  `uvicorn bhf_web.app:app`; it does not reference the console.
- Public runtime and CKP1-CKP5 checks remain green, and existing packaging tests
  confirm required reader resources remain included.
- The environment's `.venv` does not include project build tooling
  (`setuptools`/`build`/`pip`), so no authoritative wheel/sdist was built here;
  exclusion is proven by the setuptools discovery/MANIFEST configuration plus
  packaging tests. CI packaging jobs remain the authoritative built-package
  check and were not weakened.

## Verification results

Observed in this worktree on 2026-12-30:

```sh
# PRI2-PRI8 Python acceptance suite
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri2.py tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri4.py tests/test_podcast_research_pri5.py \
  tests/test_podcast_research_pri6.py tests/test_podcast_research_pri7.py \
  tests/test_podcast_research_pri8.py
# 167 passed

# Existing console Playwright coverage
.venv/bin/python -m pytest -q tests/playwright/test_research_console.py
# 4 passed

# PRI8 console Playwright workflow and screenshot capture
BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 \
.venv/bin/python -m pytest -q tests/playwright/test_research_console_pri8.py
# 1 passed

# Targeted research, packaging, security, Docker, dependencies
.venv/bin/python -m pytest -q \
  tests/test_naked_bible_*.py tests/test_unified_research.py \
  tests/test_unified_research_route.py tests/test_research_trails.py \
  tests/test_research_category_coverage.py \
  tests/test_narrative_explorer_api.py tests/test_ckp4_research_index.py \
  tests/test_ckp5_storage_and_scripture.py \
  tests/test_release_path_sanitization.py tests/test_vercel_packaging.py \
  tests/test_security_hardening.py tests/test_docker_compose.py \
  tests/test_project_dependencies.py
# 197 passed, 1 skipped

# Framework, fixtures, research integrity, and Naked Bible validation
.venv/bin/python tools/validate.py framework/          # OK - 94 modules valid
.venv/bin/python tools/podcast_research.py fixtures validate  # valid: true
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri8/research-integrity \
  --database .bhf-benchmark-evidence/pri8/ckl-integrity.sqlite
# tests=7 failures=0 skipped=1
.venv/bin/python scripts/validate_naked_bible_artifacts.py  # valid: true
.venv/bin/python tools/naked_bible_research.py validate      # valid: true
```

The four PRI8 screenshots were opened and visually inspected: the desktop Git
page shows the title, verified candidate table, and preview state; the mobile
Git page shows the verified preview summary and diff without horizontal page
overflow; the desktop and mobile Worker pages show the honest operational state
panel, `execution verified: no`, and state legend.

## Limitations and outstanding work

- Actual operator-attended Freebuff synthetic smoke execution remains
  outstanding; the recorded status is operator-attested metadata only.
- No real GitHub publication, push, PR, merge, deployment, or production
  promotion was performed. Tests use fake executables and isolated local
  repositories only.
- No real podcast material was ingested and no real research was published.
- PRI9 (source-independent public runtime adapters and deployment) was
  implemented after this PRI8 report; see the
  [PRI9 report](podcast-ingestion-pri9-report.md).
- The console remains a local single-operator/reviewer tool authenticated by
  local tokens; it is not an internet-facing service and must not be exposed
  publicly.
- Authoritative wheel/sdist building was deferred to CI in this PRI8 work
  because the worktree `.venv` lacked build tooling; PRI9 later resolved this
  with an isolated `uv build` and extracted-wheel smoke test. See the
  [PRI9 report](podcast-ingestion-pri9-report.md).

## Reproduction commands

```sh
# Start the isolated synthetic demo console for manual owner inspection
.venv/bin/python -m tools.research_console.server --demo
# Open http://127.0.0.1:8790/ with the tokens printed at startup.

# Run the PRI8 suite
.venv/bin/python -m pytest -q tests/test_podcast_research_pri8.py

# Run console Playwright suites and refresh PRI8 screenshots
.venv/bin/python -m pytest -q tests/playwright/test_research_console.py
BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 \
.venv/bin/python -m pytest -q tests/playwright/test_research_console_pri8.py

git diff --check
```
