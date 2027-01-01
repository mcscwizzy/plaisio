# PLAISIO Research Console operations runbook

Applies to the private, local-only PLAISIO Research Console under
`tools/research_console/` on branch `feature/podcast-research-ingestion`
(PR #143, ready for review). This runbook covers start, stop, authorized Git publication,
operator-attended Freebuff work, recovery, backup/restore, and deployment
boundaries. It uses synthetic fixtures and private ignored state only; never
ingest real podcast material or publish real research without the documented
rights, review, and publication gates.

## Safety invariants

- The console binds to `127.0.0.1:8790` by default and is **not** an
  internet-facing service. Never expose it publicly or bind it to `0.0.0.0`
  without an explicit, deliberate local-network decision.
- Sign in with the local operator or reviewer token; never store tokens,
  passwords, or API keys in console forms, commits, logs, or documentation.
  State-changing forms reject credential-like fields.
- Operator permissions: `view`, `worker`, `git` (queue, registry, workers,
  prompts, backups, Git publication). Reviewer permissions: `view`, `review`,
  `rights`, `publication`. Only a human reviewer can approve observations,
  record rights decisions, or generate publication artifacts.
- Never commit private audit manifests, transcripts, credentials, demo records,
  backups, queue databases, or pending research. Never merge a console PR,
  push protected branches (`master`, `preview`, `main`), or promote to master
  from the console.
- Run tests with fake `git`/`gh` executables and isolated repositories. Do not
  perform real GitHub actions during testing.

## Start and stop

Start the isolated synthetic demo workspace:

```sh
.venv/bin/python -m tools.research_console.server --demo
# Open http://127.0.0.1:8790/ and sign in with the token printed at startup.
```

Use a private state directory for real operator work (still synthetic until
rights/review are recorded):

```sh
.venv/bin/python -m tools.research_console.server \
  --state-dir .bhf-data/podcast-research
```

Useful options:

- `--rebuild-demo` rebuilds a **demo-marked** workspace only. It refuses
  private non-demo state with `DEMO_STATE_NOT_EMPTY`; use a separate
  `--state-dir` instead. Demo reset never overwrites non-demo research state.
- `--registry PATH` selects a private draft registry (never the tracked
  registry for demo/research edits).
- `--git-repo-root PATH` selects an isolated Git repository for publication
  actions; `--git-binary` and `--gh-binary` select local executables.
- `--operator-token` / `--reviewer-token` supply local tokens; otherwise they
  are read/generated in private `console/session_tokens.json`.
- `--allow-non-loopback` is required for any non-loopback bind; avoid it on
  shared networks.

Stop the console with `Ctrl+C` (or SIGTERM). State remains in the private state
root. The server disables access logging so local tokens and private paths are
not written to logs.

Private state layout (ignored by Git and excluded from deployments):

```text
.bhf-data/podcast-research/
  queue.sqlite          # queue, jobs, sessions, leases, checkpoints
  review.sqlite         # observations, editorial decisions, rights history
  console.sqlite        # append-only console audit
  console/              # private registry, settings, tokens, signing secret, smoke status
  prompts/              # generated prompt files
  checkpoints/          # worker checkpoints and proposals
  inbox/                # proposal inboxes
  publication/          # private publication artifact output
  backups/              # verified private backups
  logs/                 # metadata-only worker session log
  git-worktrees/        # isolated publication branch worktrees
```

Credentials (`console/session_tokens.json`, `console/session_secret.txt`) are
excluded from backups. Normalized transcript caches are excluded from backups
by default and from deployments.

## Authorized operator-assisted local transcript import

Use this only after acquisition rights are `granted` with an evidence
reference, and after processing rights are recorded before normalization. It
never makes network requests and does not fetch Tapesearch or any other
provider automatically. The Forgotten Jesus preparation report
(`docs/podcast-ingestion-forgotten-jesus-onboarding-report.md`) shows the
concrete onboarding state; the procedure is generic for future sources.

1. Put the authorized transcript file in the private, ignored import directory
   `<state-dir>/imports/<source_id>/` (regular file only; no symlinks).
2. Dry-run the import to verify rights, path, checksum, and content type with
   zero writes:
   ```sh
   .venv/bin/python tools/podcast_research.py import-local \
     --source <source_id> --episode <episode_id> \
     --file imports/<source_id>/<file>.vtt \
     --provider <provider-label> --provider-reference <reference> \
     --registry <private-registry> --base-dir . \
     --state-dir <private-state> --dry-run --json
   ```
3. Run the same command without `--dry-run` to store the bytes in the private
   cache and write the acquisition checkpoint. `--content-type` is optional
   for `.txt`, `.html`, `.vtt`, `.srt`, and `.pdf`. Unchanged bytes return
   `unchanged` with zero writes; changed bytes create a new revision while
   retaining earlier blobs and checkpoints.
4. Run the existing `normalize` stage for the episode. Processing rights are
   checked there; missing or denied rights block with no normalized document.
5. Reload Research Studio and continue with the guided workflow below. Record
   provider attribution and caveats (for example third-party AI-generated
   transcripts without verified speaker labels) in review notes and proposals.

Never import unauthorized files, automate bulk downloads, scrape provider
sites, or commit private imports, transcripts, or provider credentials.

## Guided Research Studio workflow (PRI10B)

The console presents six primary sections: **Dashboard**, **Podcasts**,
**Research**, **Review**, **Publish**, and **Settings**. Previous routes remain
available as advanced views under the relevant section (for example Podcast
Registry and Episodes under Podcasts, Job Queue and Worker Manager under
Research, Rights/Publication/Git Publication under Publish, and Prompt Manager/
Research Quality/Synthetic Smoke Test under Settings).

1. **Dashboard** (`/`) shows actionable work, genuine completed/remaining
   progress, pending reviews, errors, and a prominent **Continue Research**
   action.
2. **Podcasts** (`/podcasts`) provides searchable source cards, season-grouped
   episodes, transcript availability, independent rights statuses, research
   progress, and episode selection. Naked Bible compatibility is read-only with
   no acquisition, queue, review, or publication controls.
3. **Research** (`/research`) guides the operator through: Select Episodes →
   Prepare Research → Run Freebuff → Import Results → Review Observations. Each
   state shows one obvious next action:
   - **Prepare Research** creates a prompt for unfinished episodes only.
   - **Copy Prompt** copies the generated prompt.
   - **Copy launch command** copies the documented Freebuff interactive command
     `freebuff --cwd .`. Only the documented flags (`--continue`, `--cwd`,
     `--trust-agents`, `--version`, `--help`) are listed; the console never
     invents headless, timeout, exec, or structured-output flags.
   - Open Freebuff manually in your own terminal or browser. The console never
     executes Freebuff, simulates keyboard input, or chains sessions, and a
     session record/lease does not prove an external process is running.
   - **Check for proposal files** runs bounded read-only polling (at most 10
     checks at 3-second intervals). It sends GET requests only and never imports
     automatically. When completed proposal files are detected, the page moves
     to **Import Results** and shows the explicit Import form without a manual
     refresh.
   - **Import completed proposals** is an explicit validated ingestion action.
     The summary reports accepted, duplicate, quarantined, rejected, and error
     counts; re-import is idempotent.
4. **Continue Research / recovery:** expired leases show a plain warning and an
   explicit recover action. Interrupted or authentication/usage-limit sessions
   explain the state without bypassing limits. Continuation prompts are explicit,
   assign unfinished episodes only, preserve checkpoints/attempt accounting, and
   never reassign completed work. Generating a new session while an active
   session exists requires confirmation.
5. **Review** (`/review`) shows readable observation cards with the research
   claim, podcast/episode, Scripture references, classification/grounding,
   evidence locators, conflicts/competing interpretations, and **Approve…**,
   **Edit…**, **Reject…**, **Withhold…** actions. Raw identifiers and diagnostics
   live in expandable panels; human confirmation/revision behavior is unchanged.
6. **Publish** (`/publish`) shows a plain-language readiness checklist, missing
   rights/review decisions, artifact preview, and links to separately authorized
   Git actions. Fail-closed publication gates remain enforced.
7. **Settings** (`/settings`) moves advanced queue controls, worker diagnostics,
   prompt management, backups, audit history, research quality, registry edits,
   and synthetic smoke testing into one place. Operator/reviewer identity fields
   ask for a human name, not a login token; credentials are rejected and never
   echoed.
8. **Guided synthetic smoke test** (`/settings/smoke`) covers: Prepare synthetic
   episode, Copy prompt, Run Freebuff manually, Ingest proposal, Verify draft
   observations, Record manual test outcome. If an unfinished synthetic smoke job
   exists, the console warns and refuses a duplicate with `SMOKE_JOB_UNFINISHED`
   unless the operator explicitly confirms `allow_unfinished_duplicate=yes`.
   Guided preparation is available only in the marked demo workspace; real
   workspaces show a clear warning and cannot prepare smoke jobs there. Bounded
   read-only polling at `GET /settings/smoke/poll?job_id=<job-id>` detects
   completed proposal files and shows the explicit ingest action without a
   manual refresh. Smoke acceptance is never marked automatically.

See [the PRI10B report](podcast-ingestion-pri10b-report.md) for verification
results, screenshots, and limitations.

## Authorized Git publication procedure

Prerequisites:

1. Sign in as **operator** (the Git page is read-only for reviewer sessions).
2. On **Publication**, generate and verify a deterministic publication artifact
   for the selected source and channel. Git publication refuses missing,
   tampered, stale, or currently ineligible artifacts.
3. Confirm local `git` is available and authenticated for pushes to your fork/
   origin, and local `gh` is authenticated for draft PR creation. The console
   never asks for, stores, or logs credentials; it uses your existing local
   authentication.
4. Work only in the expected repository. For a dry-run or test, use an isolated
   local repository and fake tools.

Steps in **Git Publication** (`/git`):

1. Select the verified candidate source/channel and open the preview.
2. Review the exact allowlisted target paths, hashes, file statuses, diff,
   branch name, default commit message, protected branches, and fixed PR target
   (`preview`, draft). Only files under
   `bhf_web/data/podcast-publication/<source_id>/` ending in `.public.json` or
   `.manifest.json` are allowed. Private paths, transcripts, secrets, backups,
   databases, demo records, and pending research are refused.
3. **Create publication branch** (first confirmation): creates a dedicated
   `research-console/publication-*` branch and isolated worktree under
   `git-worktrees/`. Protected branch names are rejected.
4. **Create publication commit** (second confirmation): copies only the approved
   public files into the worktree, stages them with explicit paths, checks for
   disallowed/untracked files, runs `git diff --cached --check`, and commits
   with one literal message argument (no shell).
5. **Push feature branch** (third confirmation): pushes the feature branch to
   `origin` using existing local Git auth. Push requires a prior successful
   commit and a clean worktree.
6. **Open draft PR targeting preview** (fourth confirmation): runs
   `gh pr create --base preview --head <branch> --draft` after a prior
   successful push. The base is fixed to `preview`; the console displays the
   resulting PR URL and full operation history.

The console never merges a PR, never pushes to protected branches, never
deploys, and never promotes to `master`. If a PR is unwanted, close it using
normal GitHub review actions outside the console; do not bypass branch
protection. If a push or PR fails, inspect the displayed error and operation
history; fix local auth/remote setup and repeat that confirmed action.

## Freebuff operator-attended procedure

The console does not run Freebuff headlessly, does not start unsupported CLI
flags, does not automatically chain sessions, and never bypasses provider
authentication or usage limits.

1. On **Research**, select the job, use **Prepare research prompt** (or the
   explicit continuation prompt action for unfinished work), then **Copy
   Prompt**. The advanced **Worker Manager** page remains available for the same
   prompt workflow. Prompts cover unfinished assigned episodes only with a
   45–50 minute bounded session budget.
2. Open Freebuff manually in your own terminal/browser as an operator-attended
   session, paste the generated prompt, and work only on the assigned synthetic/
   authorized episodes.
3. Have the worker write one complete atomic JSON proposal per session to the
   job inbox; do not paste transcripts, credentials, or private research into
   the console.
4. Return to **Research** and check for proposal files, then use **Import
   completed proposals** (or the advanced Worker Manager **Detect proposals /
   ingest** control) to ingest completed proposal files. Re-ingesting is
   idempotent and reports duplicates.
   Proposals stay draft/pending/ineligible; only human review can change those
   states. Proposals attempting review/rights/publication authorization are
   quarantined with `PROPOSAL_AUTHORIZATION_FORBIDDEN`.
5. If the session stops for authentication/usage limits, the job/session shows
   `paused_limit`; resumable state is preserved. Do not attempt to bypass limits.
   Start a later attended session when allowed.
6. If a lease expires or a session is interrupted, the Worker page shows
   `expired`/`interrupted`, the assignment detail, interrupted-session count,
   and recovery steps. Ingest complete proposals first, then use **Recover
   expired leases** on the Worker/Queue page. Remaining episodes return to
   pending with attempt accounting; completed episodes are never reassigned.
7. Use **Open job** with a continuation prompt to write a fresh session prompt
   for unfinished episodes only (no prior conversation history).

### Worker state meanings

- `active_unverified`: a session record and unexpired lease exist, but the
  console cannot see or confirm an external Freebuff process. Never assume the
  worker is running.
- `expired`: lease expired; treat the worker as stopped/interrupted and recover.
- `paused_limit`: provider authentication/usage limit stopped the session;
  resumable state is preserved.
- `interrupted`: session ended or was replaced before all assigned work
  finished; ingest complete proposals and continue remaining episodes.
- `completed`: assigned work finished and the session closed.
- `unverified` (job running without active session): no active session record;
  do not assume a worker is running.

The local metadata-only worker log is `<state>/logs/worker-sessions.jsonl`; it
contains no prompt text, transcripts, or credentials.

### Synthetic Freebuff smoke-test workflow

Purpose: validate the prompt/inbox workflow with synthetic fixtures before any
real source onboarding. Use only synthetic demo fixtures and an isolated state
root. **Actual attended execution remains outstanding until the owner runs the
manual synthetic session and records completion.** Do not record completion
without executing the manual run.

#### Owner instructions

1. Start a dedicated marked synthetic demo workspace in a terminal from the
   repository root. Use a fresh ignored state path if the old one is stale:

   ```sh
   .venv/bin/python -m tools.research_console.server \
     --demo --state-dir .bhf-data/podcast-research-smoke
   ```

   Keep the printed `operator` token private. Open the printed URL
   (`http://127.0.0.1:8790/` by default) in a local browser and sign in as
   operator.

2. Open **Settings → Synthetic Smoke Test** (`/settings/smoke`). On the guided
   screen, enter your human name (operator identity), tick the confirmation
   checkbox, and click **Prepare synthetic smoke job**. If an unfinished
   synthetic smoke job already exists, the console warns and refuses a duplicate
   unless you continue the existing job or explicitly confirm
   `allow_unfinished_duplicate=yes`. This creates one isolated synthetic
   `freebuff-interactive` job for `pri5-workshop:ep-inferred` (45 minute budget)
   and its first prompt. The advanced **Worker Manager** smoke card remains
   available as a fallback. Preparation is available only in a marked synthetic
   demo workspace; a real private workspace shows a real-workspace warning and
   refuses `/settings/smoke/prepare` with `SMOKE_SYNTHETIC_WORKSPACE_REQUIRED`.

3. Read the **Generated prompt** textarea or click **Copy Prompt**. It contains
   the synthetic assignment, prompt hash, output contract, and inbox location
   (`<state-dir>/inbox/<job-id>/`). Also note the **Prompt file** path shown in
   the active session details. Do not paste real podcast material into Freebuff
   or into the console.

4. Open Freebuff manually in your own terminal or browser as an operator-attended
   session. Paste the generated prompt. Tell Freebuff to write exactly one
   complete atomic JSON proposal file for the assigned synthetic episode into
   the job inbox shown in the prompt. The file must match the prompt's
   `proposal.schema.json` contract and include `prompt_sha256`,
   `assignment`, `chunk_coverage`, and synthetic observation data. Do not accept
   terminal conversation text as the proposal. Do not edit review, rights, or
   publication status in the file.

5. Return to **Worker Manager** for the same job. Under **Proposal inbox**, check
   that one proposal JSON file appears. Click **Detect and ingest proposals**.
   Confirm the ingest summary shows `accepted 1`, `quarantined 0`, `rejected 0`,
   and `errors 0`. If the console quarantines the file, read the displayed
   reason, correct the proposal with Freebuff, and ingest again; ingestion is
   idempotent for already accepted files.

6. Confirm the resulting observation stays draft, pending, and
   publication-ineligible. It must not grant human review, quotation/rights, or
   publication. Optionally verify from a second terminal:

   ```sh
   .venv/bin/python tools/podcast_research.py queue status \
     --state-dir .bhf-data/podcast-research-smoke --job <job-id> --json
   .venv/bin/python tools/podcast_research.py queue coverage \
     --state-dir .bhf-data/podcast-research-smoke --job <job-id> --json
   .venv/bin/python tools/podcast_research.py queue validate \
     --state-dir .bhf-data/podcast-research-smoke --job <job-id> --json
   ```

   Check that validation reports `reviewed: false` and
   `publication_eligibility_granted: false`, with coverage only for the assigned
   synthetic chunks.

7. On the **Settings → Synthetic Smoke Test** screen (or the advanced Worker
   Manager smoke card), record the operator-attested outcome. Enter your human
   name (operator identity), not a login token, and a short note that describes
   the manual run and validation result. Select `completed` only after steps 4–6
   succeeded. Tick the confirmation checkbox and click **Record smoke-test
   outcome**. The console did not execute Freebuff; status is stored at
   `<console_dir>/synthetic-smoke-test.json` with
   `console_executed_attended_session: false`.

For a private non-demo workspace, smoke preparation is refused in the console
(`SMOKE_SYNTHETIC_WORKSPACE_REQUIRED`); use a separate marked synthetic demo
workspace as above. The console does not execute Freebuff, does not simulate a
session, and does not mark the manual test complete on its own. Keep the
ignored smoke state local, or remove that specific synthetic smoke directory
when finished.

## Backup and restore

Create a backup from **Settings** (or `BackupService.create_backup`) while the
console is idle or serving active jobs; SQLite online backup snapshots
consistent databases during active operations. Backups include queue, review,
and console databases plus prompts, checkpoints, proposals/inbox, publication
output, and private registry/settings, all with SHA-256 manifest verification.
Tokens, signing secret, and normalized transcript cache are excluded by default.

Restore procedure:

1. **Dry-run first:** use **Dry-run restore** on a backup row (or submit
   `dry_run=yes`). Dry-run validates the manifest and checksums and reports the
   plan without writing live state or creating a backup.
2. Stop the console before a routine live restore if another process may hold
   private databases open.
3. **Verify** the backup row; then use **Restore** with explicit confirmation.
   Restore validates checksums, creates an automatic pre-restore backup, and
   replaces databases and included state/console config files.
4. If restore is interrupted, the console attempts automatic rollback from the
   pre-restore backup and reports `BACKUP_RESTORE_INTERRUPTED` with
   `rolled_back: true` (or records a rollback error for manual recovery). Inspect
   the pre-restore backup and logs before retrying.
5. Corrupted backups fail verification (`BACKUP_CHECKSUM_INVALID`) and are
   refused before live state is touched. Never hand-edit backup files; create a
   new backup instead.

Backups live under the ignored private state root and must never be committed
or deployed. Do not copy credentials or transcript caches into backup folders.

## Stop/restart recovery during an active job

1. Stop the console (for example `Ctrl+C` or SIGTERM) during an active job. The
   queue checkpoint state remains in `queue.sqlite`, prompts/checkpoints, and
   the inbox.
2. Restart the console against the same private `--state-dir` and registry.
3. On **Worker Manager**, inspect the job status/worker state. If complete
   proposal files exist, **ingest proposals first**; ingestion is idempotent and
   does not duplicate already accepted proposals.
4. If the session lease is expired, recover the lease to return unfinished
   episodes to pending with attempt accounting; completed episodes remain
   complete and are not lost or reassigned.
5. Generate a continuation prompt for unfinished episodes only and start a fresh
   operator-attended session manually when required. No automatic chaining or
   provider-limit bypass occurs.

The PRI8 acceptance tests cover restart/lease recovery, idempotent proposal
ingestion, and interrupted restore rollback with synthetic state.

## Incident and credential handling

- Session tokens and signing secret are local files under private
  `console/`. If a local token may have leaked, stop the console, replace the
  affected token in `console/session_tokens.json` (or provide new tokens via
  `--operator-token`/`--reviewer-token` on restart), remove
  `console/session_secret.txt` to invalidate existing cookies, and restart.
- Never place tokens in form fields, Git publication forms, commit messages, PR
  bodies, docs, tests, or tracked files. The console rejects credential-like
  form fields with `CONSOLE_CREDENTIAL_FIELD_FORBIDDEN` and redacts audit
  details before storage.
- If Git publication is refused, read the console error code and operation
  history. Codes include `GIT_ARTIFACT_UNVERIFIED`, `GIT_ARTIFACT_STALE`,
  `GIT_ARTIFACT_NOT_ELIGIBLE`, `GIT_PATH_DISALLOWED`, `GIT_SYMLINK_UNSAFE`,
  `GIT_PROTECTED_BRANCH`, `GIT_BRANCH_PREFIX_REQUIRED`, `GIT_DISALLOWED_FILES`,
  `GIT_DIFF_CHECK_FAILED`, `GIT_COMMIT_REQUIRED`, `GIT_PUSH_REQUIRED`,
  `GIT_PR_BASE_NOT_ALLOWED`, and `GIT_ARTIFACT_PRIVATE_CONTENT`.
- If a request returns HTTP 421 `HOST_INVALID`, check the local host/port and
  `--host`/`--port`; DNS rebinding/foreign hostnames are blocked by design.
  HTTP 413 `REQUEST_TOO_LARGE` means the request exceeded the local size limit.

## Deployment boundary checks

Before merging console or packaging changes, run:

```sh
.venv/bin/python -m pytest -q tests/test_podcast_research_pri8.py \
  tests/test_vercel_packaging.py tests/test_security_hardening.py \
  tests/test_docker_compose.py tests/test_project_dependencies.py
```

Boundary rules enforced by tests and configuration:

- `.vercelignore` and `.dockerignore` explicitly exclude
  `tools/research_console/**` and `.bhf-data/podcast-research/**`.
- `vercel.json` keeps `excludeFiles == "{.bhf-data/**,build/**}"` and never
  includes console or state paths.
- `pyproject.toml` setuptools package discovery excludes `tools` and
  `research_console`; `MANIFEST.in` omits console, state, backups, and
  transcripts. `requirements-gui.txt` is excluded from Vercel and Docker.
- The public runtime has no import path to the console and continues to serve
  CKP1–CKP5 resources unchanged.

## Quick verification commands

```sh
# PRI2-PRI10B suite (security, governance, packaging, guided workflow)
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri2.py tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri4.py tests/test_podcast_research_pri5.py \
  tests/test_podcast_research_pri6.py tests/test_podcast_research_pri7.py \
  tests/test_podcast_research_pri8.py tests/test_podcast_research_pri9.py \
  tests/test_podcast_research_pri10a.py tests/test_podcast_research_pri10b.py

# Console Playwright coverage (desktop/mobile guided journey included)
.venv/bin/python -m pytest -q tests/playwright/test_research_console.py
.venv/bin/python -m pytest -q tests/playwright/test_research_console_pri8.py
.venv/bin/python -m pytest -q tests/playwright/test_research_console_pri10b.py

# Optional desktop/mobile guided journey screenshot capture for PRI10B
BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 \
  .venv/bin/python -m pytest -q tests/playwright/test_research_console_pri10b.py

# Frontend tests
node --test tests/frontend/*.test.js

# Framework, fixtures, research integrity, and Naked Bible validation
.venv/bin/python tools/validate.py framework/
.venv/bin/python tools/podcast_research.py fixtures validate
.venv/bin/python scripts/check_research_integrity.py \
  --artifacts .bhf-benchmark-evidence/pri8/research-integrity \
  --database .bhf-benchmark-evidence/pri8/ckl-integrity.sqlite
.venv/bin/python scripts/validate_naked_bible_artifacts.py
.venv/bin/python tools/naked_bible_research.py validate

git diff --check
```

See [the PRI8 report](podcast-ingestion-pri8-report.md) and
[PRI10B report](podcast-ingestion-pri10b-report.md) for implementation details,
verification results, screenshots, and outstanding items.

### Final PRI1–PRI10B verification evidence (2026-12-31)

Baseline commit `61af8ca8`; see
[the PRI10B report](podcast-ingestion-pri10b-report.md) section 6 for details.

- Python PRI2–PRI10B suites: **218 passed**, 1 warning in 113.36s.
- Security, packaging, release-workflow, compatibility, and packaging-exclusion
  suites: **93 passed** in 22.93s; `tools/validate.py framework/` passed
  **94 modules**; podcast fixtures validate passed with 0 errors.
- Research integrity checks: 7 checks, **0 failures**, 1 documented skip
  (private transcript cache not committed).
- Playwright Chromium `tests/playwright`: **76 passed**, 1 warning in 328.21s.
- Playwright WebKit `tests/webkit`: **13 passed** in 62.12s.
- Frontend `node --test tests/frontend/*.test.js`: **385 passed**.
- Production Docker: compose config passed; image built; container healthy;
  `scripts/verify_production_docker.py` passed **14/14** checks.
- `git diff --check`: passed.

PRI10B limitations: actual operator-attended Freebuff synthetic smoke execution
remains outstanding (tests use synthetic `FakeWorkerAdapter` fixtures); no real
podcast was acquired or published; no real GitHub action ran; hosted Vercel
preview verification remains blocked locally by missing CLI/project link/token;
the updated screenshots were not recaptured; dark mode follows
`prefers-color-scheme` without a manual toggle; and PRI10 onboarding remains
unstarted.
