# PRI10B report: PLAISIO Research Studio guided UX redesign

Date: 2026-12-31
Branch: `feature/podcast-research-ingestion`
Draft PR: #143 (base `preview`)
Scope: PRI10B only. This is a UX refinement of the private Research Console.
No architecture rewrite, real podcast ingestion, CKL scholarship change, rights
control weakening, real GitHub action, merge, promotion, or next phase.

## 1. Summary

The private Research Console now presents a simple guided Research Studio
workflow while preserving all PRI1–PRI10A backend functionality, security,
validation, governance, rights checks, publication gates, and performance
acceptance targets.

Primary navigation replaced the crowded eleven-page navigation with exactly six
sections:

1. Dashboard
2. Podcasts
3. Research
4. Review
5. Publish
6. Settings

All previous routes remain available and functional. Advanced views are shown
as secondary links under their parent section:

- Podcasts: Podcast Registry, Episodes (advanced)
- Research: Job Queue (advanced), Worker Manager (advanced)
- Publish: Rights Management, Publication output, Git Publication
- Settings: Research Quality, Prompt Manager, Synthetic Smoke Test

Existing route paths, permissions, CSRF/origin checks, forms, selectors, and
publication safeguards were preserved.

## 2. Guided operator experience

### Dashboard (`/`)

- Shows the current research job state, genuine completed/remaining progress,
  pending reviews, errors to check, open session-record count, actionable work,
  and research job rows.
- Prominent **Continue Research** action (or **Review observations** when the
  active state is editorial review).
- Technical diagnostics remain in expandable panels or advanced views.
- Genuine progress uses queue/checkpoint state, not claim counts or unverified
  worker assumptions.

### Podcasts (`/podcasts`)

- Search by podcast name, episode title, or episode ID.
- Source cards show transcript availability, independent rights statuses,
  research progress, and editorial review counts.
- Episodes are grouped by season where season data is available and show
  episode metadata, transcript availability, normalization status, research
  status, and review-state counts.
- Selectable normalized episodes can create a guided research batch directly
  from Podcasts.
- Naked Bible compatibility is displayed from the tracked registry as a
  read-only card with no acquisition, queue, review, or publication controls.

### Research (`/research`)

The guided workflow is:

`Select Episodes → Prepare Research → Run Freebuff → Import Results → Review Observations`

Each state shows one obvious next action:

- `select_episodes`: choose episodes in Podcasts.
- `prepare_research`: create the prompt for unfinished episodes only.
- `run_freebuff`: copy the prompt and run Freebuff manually.
- `import_results`: explicitly ingest completed proposal files.
- `review_observations`: open human editorial review.
- `continue_research`: recover/continue unfinished work explicitly.
- `complete`: finished or cancelled job with completed work preserved.

The Run Freebuff state provides:

- **Copy Prompt** button for the generated prompt.
- Copyable documented terminal launch command: `freebuff --cwd .`
- Documented flags only: `--continue`, `--cwd`, `--trust-agents`, `--version`,
  `--help`.
- Plain-language numbered instructions.
- Explicit statement that a session record or active lease does not prove an
  external Freebuff process is running.
- Bounded read-only proposal-file polling: the UI defaults to at most 10 checks
  at 3 second intervals and stops at the limit or when proposals appear. It
  sends GET requests only, makes zero writes, and never imports automatically.
- Explicit validated proposal ingestion with an import summary; re-ingestion is
  idempotent and reports duplicates.

The console never executes Freebuff, never simulates keyboard input, never
invents CLI flags, never chains sessions automatically, and never implies that
an active lease proves an external process is running.

### Session continuation and recovery

- Resumable multi-episode jobs remain supported.
- Expired leases show a clear warning, an explicit **Recover expired lease**
  action, and a continuation prompt action only after recovery.
- Interruption and provider authentication/usage-limit messages are plain
  language and state that limits are never bypassed.
- Generating another session while an active session exists still requires
  explicit confirmation.
- Continuation prompts assign unfinished episodes only. Completed episodes and
  recovered attempt accounting stay intact.

### Editorial Review (`/review`)

- Observation cards show the research claim prominently, podcast and episode,
  Scripture references, classification and grounding, evidence locator count,
  and conflict/competing-interpretation indicators.
- Cards provide **Approve…**, **Edit…**, **Reject…**, and **Withhold…** actions
  that lead to the existing confirmed human review forms.
- Observation detail shows the research claim, podcast/episode, evidence
  locators, conflicts and competing interpretations, classification/grounding,
  and editorial actions.
- Raw identifiers, hashes, provenance, and signal diagnostics are moved into
  expandable `<details>` panels.
- Existing human-review confirmation, revisions, comparison, edit validation,
  approval binding, stale approval handling, and individual decision checks are
  unchanged. Automated signals never approve observations.

### Publish (`/publish`)

- Plain-language readiness checklist for acquisition, processing, quotation, and
  publication rights, human review decisions, generated artifact, and rebuild
  verification.
- Lists missing rights or review decisions with their current status.
- Shows artifact preview and existing output/verification state.
- Git actions remain separately authorized on the dedicated Git Publication
  page; no Git form was added to `/publish`.
- Fail-closed publication behavior is unchanged: rights/review/artifact/
  verification gates are still enforced server-side.

### Settings and synthetic smoke testing

- Advanced queue controls, worker diagnostics, prompt management, backups,
  audit history, research quality, registry editing, and synthetic testing are
  discoverable from **Settings**.
- New guided synthetic smoke screen (`/settings/smoke`) covers all six steps:
  1. Prepare synthetic episode
  2. Copy prompt
  3. Run Freebuff manually
  4. Ingest proposal
  5. Verify draft observations
  6. Record manual test outcome
- Duplicate prevention: if an unfinished synthetic smoke job exists, preparing
  another is refused with `SMOKE_JOB_UNFINISHED` unless the operator explicitly
  confirms `allow_unfinished_duplicate=yes`. The screen shows a warning and
  continue-existing link.
- Smoke acceptance is never marked automatically. Recorded outcomes are
  operator-attested metadata only with `console_executed_attended_session:
  false` and `synthetic_only: true`.
- The screen clearly distinguishes the marked synthetic demo workspace from a
  real private research workspace; guided smoke preparation is refused outside
  the demo workspace.
- Operator/reviewer identity labels say **Human name (operator identity)** and
  not to paste login tokens. Local tokens are not echoed in pages.

### Visual design and accessibility

- Preserved the olive, parchment, and forest-green PLAISIO palette.
- Added responsive workflow steps, source cards, checklist, next-action panel,
  command box, secondary navigation, and smoke-step layouts.
- Interactive controls have minimum 44px targets, visible focus states, semantic
  headings/labels/landmarks, keyboard-accessible controls, skip link, and
  `aria-current` navigation state.
- Added `prefers-color-scheme: dark` palette support using the existing CSS
  variables. No new frontend dependency or framework was added.
- Retained the FastAPI/Jinja2/SQLite/lightweight JS/CSS architecture and strict
  local CSP (`script-src 'self'`, `style-src 'self'`, `connect-src 'self'`).

## 2.1 Usability correction (PRI10B follow-up)

Focused usability correction on the same branch and draft PR #143:

- Bounded read-only polling now transitions the guided Research page to
  **Import Results** as soon as completed proposal files are detected. The
  primary Next action panel shows the explicit **Import completed proposals**
  form (with its CSRF token) without a manual page refresh. The script only
  reveals the form; it never submits or imports automatically.
- The synthetic smoke screen now has equivalent bounded read-only polling at
  `GET /settings/smoke/poll?job_id=<job-id>`. When proposal files are detected,
  the Ingest proposal step becomes current and the explicit ingest button
  appears without a reload. The route keeps session and view-permission checks
  and returns `read_only: true` with zero writes.
- Generated prompt text, raw identifiers, session metadata, and technical
  instructions are collapsed in `<details>` panels by default on both screens.
  The Copy Prompt and primary Next action buttons stay visible.
- The primary guided workflow shows one prominent current step, its progress
  (`Step N of 5`, episode progress bar, completed/remaining counts), and its
  next action. The full five-step list is collapsed under an expandable
  summary.
- Misleading `running` labels are replaced with **Awaiting Freebuff results**
  (and `(execution unverified)` in worker state labels) because the console
  cannot verify an external Freebuff process.
- Added Playwright Chromium regressions for the guided Research workflow and
  the synthetic smoke screen that start with an empty inbox, create a synthetic
  proposal, detect it without reloading or navigating, and then import it
  explicitly.
- Ingestion remains an explicit validated POST with CSRF, human confirmation
  where required, rights controls, permissions, and security boundaries
  unchanged.

The screenshots under `docs/screenshots/research-console/` were not recaptured
for this correction.

## 3. Files changed

- `tools/research_console/service.py`: guided workflow views, read-only polling
  payload, publication readiness, smoke view, smoke duplicate prevention, review
  card enrichment/preselected decision.
- `tools/research_console/app.py`: six-section navigation, advanced-view
  mapping, new guided GET/POST routes, active-page mappings, and the read-only
  `/settings/smoke/poll` endpoint.
- `tools/research_console/templates/`: new `podcasts.html`, `research.html`,
  `publish.html`, `smoke.html`; redesigned `overview.html` Dashboard; updated
  `base.html`, `settings.html`, `review.html`, `worker.html`, `git.html`.
- `tools/research_console/static/console.js`: copy-label support and bounded
  read-only proposal polling (no writes, no automatic import).
- `tools/research_console/static/console.css`: guided UI components, dark-mode
  palette, 44px targets, focus/responsive layout.
- `tests/test_podcast_research_pri10b.py`: 10 Python tests, including the
  usability correction coverage for honest labels, collapsed details, and the
  read-only smoke poll endpoint.
- `tests/playwright/test_research_console_pri10b.py`: desktop and mobile guided
  journey tests with screenshot capture, bounded polling verification, and
  no-reload detection/import regressions for Research and Synthetic Smoke Test.
- Updated expected navigation/heading assertions in PRI7/PRI8 tests to match the
  intentional UX redesign without dropping coverage.

## 4. Verification evidence

All commands were run from the repository root on the feature worktree.

### Python PRI2–PRI10B regression, security, packaging, and guided tests

```sh
.venv/bin/python -m pytest -q \
  tests/test_podcast_research_pri2.py \
  tests/test_podcast_research_pri3.py \
  tests/test_podcast_research_pri4.py \
  tests/test_podcast_research_pri5.py \
  tests/test_podcast_research_pri6.py \
  tests/test_podcast_research_pri7.py \
  tests/test_podcast_research_pri8.py \
  tests/test_podcast_research_pri9.py \
  tests/test_podcast_research_pri10a.py \
  tests/test_podcast_research_pri10b.py
```

Result: **217 passed**, 1 warning (`StarletteDeprecationWarning` for `httpx`
TestClient deprecation) in 109.07s.

PRI10B-specific Python coverage includes:

- every guided workflow state and next action;
- empty workspace, unknown job, expired-lease recovery, usage-limit message,
  cancellation, and continuation confirmation;
- multi-episode interruption preserving completed episodes/checkpoints and
  assigning only unfinished work;
- read-only proposal polling with byte-level SQLite snapshots and no action/job/
  proposal changes, partial temp file reporting, explicit ingestion, and
  idempotent re-ingestion;
- readable review cards, expandable raw diagnostics, preserved edit/decision
  forms, confirmation, revisions, and preselected actions;
- smoke duplicate prevention, explicit duplicate confirmation, demo vs real
  workspace distinction, human-name labels, credential-field rejection, and
  non-automatic operator-attested outcomes;
- anonymous/reviewer/operator permissions, CSRF/origin checks, read-only Naked
  Bible card, and token non-disclosure;
- publication readiness/fail-closed generation block, no Git forms on `/publish`
  or reviewer `/git`, and packaging exclusion of all new private files.

### Browser (Playwright Chromium) regression and guided journey

```sh
.venv/bin/python -m pytest -q \
  tests/playwright/test_research_console.py \
  tests/playwright/test_research_console_pri8.py \
  tests/playwright/test_research_console_pri10b.py
```

Result: **7 passed**, 1 warning in 41.03s.

Screenshot capture run:

```sh
BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS=1 \
  .venv/bin/python -m pytest -q tests/playwright/test_research_console_pri10b.py
```

Result: **2 passed** in 10.80s.

The PRI10B browser journey verifies:

- six primary navigation sections and responsive no-horizontal-overflow layouts;
- Podcasts search, source cards, season groups, read-only Naked Bible source, and
  episode selection;
- Prepare Research → Run Freebuff → Copy Prompt clipboard content → copyable
  `freebuff --cwd .` command;
- bounded read-only polling with an overridden test limit of 2 checks (exactly
  2 `/research/poll` requests, zero accepted proposals);
- explicit ingestion summary, draft pending observation, reviewer login, readable
  review cards/detail, Publish readiness, Settings advanced tools, and guided
  synthetic smoke preparation with duplicate warning;
- desktop (1440×900) and mobile (390×844) screenshots of the full journey.

### Frontend tests

```sh
node --test tests/frontend/*.test.js
```

Result: **385 passed**, 0 failed.

### Diff hygiene

`git diff --check` was run before commit; see delivery summary for final result.

### Screenshots (visually inspected)

All 26 PRI10B screenshots were captured from the synthetic demo workspace and
visually inspected for layout, visibility, readability, and responsive behavior:

Desktop:

- [Dashboard](screenshots/research-console/pri10b-desktop-dashboard.png)
- [Podcasts](screenshots/research-console/pri10b-desktop-podcasts.png)
- [Research prepare](screenshots/research-console/pri10b-desktop-research-prepare.png)
- [Research run Freebuff](screenshots/research-console/pri10b-desktop-research-run.png)
- [Research import results](screenshots/research-console/pri10b-desktop-research-import.png)
- [Research review observations](screenshots/research-console/pri10b-desktop-research-review.png)
- [Review observation cards](screenshots/research-console/pri10b-desktop-review-list.png)
- [Review observation detail](screenshots/research-console/pri10b-desktop-review-detail.png)
- [Review conflicts and competing interpretations](screenshots/research-console/pri10b-desktop-review-detail-conflicts.png)
- [Publish readiness and missing decisions](screenshots/research-console/pri10b-desktop-publish.png)
- [Settings advanced tools](screenshots/research-console/pri10b-desktop-settings.png)
- [Guided synthetic smoke test](screenshots/research-console/pri10b-desktop-smoke.png)
- [Smoke prompt and duplicate warning](screenshots/research-console/pri10b-desktop-smoke-prepared.png)

Mobile:

- [Dashboard](screenshots/research-console/pri10b-mobile-dashboard.png)
- [Podcasts](screenshots/research-console/pri10b-mobile-podcasts.png)
- [Research prepare](screenshots/research-console/pri10b-mobile-research-prepare.png)
- [Research run Freebuff](screenshots/research-console/pri10b-mobile-research-run.png)
- [Research import results](screenshots/research-console/pri10b-mobile-research-import.png)
- [Research review observations](screenshots/research-console/pri10b-mobile-research-review.png)
- [Review observation cards](screenshots/research-console/pri10b-mobile-review-list.png)
- [Review observation detail](screenshots/research-console/pri10b-mobile-review-detail.png)
- [Review conflicts and competing interpretations](screenshots/research-console/pri10b-mobile-review-detail-conflicts.png)
- [Publish readiness and missing decisions](screenshots/research-console/pri10b-mobile-publish.png)
- [Settings advanced tools](screenshots/research-console/pri10b-mobile-settings.png)
- [Guided synthetic smoke test](screenshots/research-console/pri10b-mobile-smoke.png)
- [Smoke prompt and duplicate warning](screenshots/research-console/pri10b-mobile-smoke-prepared.png)

## 5. Limitations and outstanding items

- Actual operator-attended Freebuff synthetic smoke execution remains
  outstanding. Tests use synthetic `FakeWorkerAdapter` fixtures and never claim
  a real Freebuff session ran.
- No real podcast was acquired, ingested, reviewed, or published. All work used
  the marked synthetic demo workspace or isolated temporary test state.
- Forgotten Jesus and BEMA Discipleship remain gated on recorded rights
  decisions and owner approval; PRI10 onboarding did not start.
- No real GitHub action was performed. Authorized Git publication remains
  operator-only, separately confirmed, and fail-closed behind verified
  publication artifacts.
- Production Docker build/run and hosted Vercel deployment verification remain
  unavailable in this local environment; packaging exclusions were tested
  statically and through existing suites.
- Dark mode is automatic through `prefers-color-scheme`; the console does not
  add a manual theme control.
- Polling is an operator-started progressive enhancement; without JavaScript,
  the page still renders the current inbox file table and explicit import form.
