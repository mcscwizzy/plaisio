# PLAISIO release management

PLAISIO uses two protected branches and pull requests for every change. Direct
pushes, deletion, and non-fast-forward updates are blocked by the repository
ruleset.

| Branch | Purpose | Required status checks |
| --- | --- | --- |
| `preview` | Protected integration branch and Dependabot target. Feature and fix PRs target this branch. | `validate`, `gui`, `WebKit Safari and PWA research tests` |
| `master` | Protected production branch. Promotion PRs target this branch. | `Production release gate` |

## Pull requests targeting preview

Open normal feature, fix, documentation, and dependency PRs against `preview`.
Preview workflows run for these pull request events: `opened`, `synchronize`,
`reopened`, `ready_for_review`, and `converted_to_draft`.

The standard pull-request checks are:

- **Validate** (`validate`): framework validation, NE-9C and NE-10
  compatibility, retirement and Narrative Explorer acceptance checks, security
  regression tests, committed profile verification, release artifact build and
  content verification, installed-wheel smoke test, and the release management
  workflow contract tests. It runs for draft and ready pull requests.
- **GUI gate** (`gui`): the required check name is unchanged. On a ready
  pull request, it passes only when both `gui-playwright` (Playwright Chromium
  migration tests) and `gui-selenium` (ordered Docker and Selenium GUI gates)
  succeed. These two suites are independent jobs so they run concurrently and
  can be retried separately.
- **WebKit Safari and PWA research tests** (`WebKit Safari and PWA research
  tests`): the Playwright WebKit suite in `tests/webkit/`, including Dig
  Deeper research, the research library, detail navigation, and existing PWA
  upgrades.
- **Browser smoke** (`Browser smoke`): a lightweight Playwright Chromium smoke
  suite (`tests/playwright/test_smoke.py`) for draft pull requests. This check
  is not a replacement for a required full-regression check.
- **Scripture Trails** (`validate-build-package`): runs when the path filter
  matches framework or Scripture Trails inputs.

### Draft pull request policy

Draft preview pull requests run the standard **Validate** checks and the
lightweight **Browser smoke** suite. The expensive full Playwright Chromium,
Selenium GUI, and WebKit browser regression suites are deferred while the pull
request is a draft.

Deferred full regression is never reported as passed:

- The full `gui-playwright` and `gui-selenium` jobs do not run for draft preview
  pull requests.
- The required `gui` gate always runs and fails closed on a draft with a clear
  message to mark the pull request ready for review. It checks the results of
  both full GUI jobs and passes only when each result is exactly `success`.
- The required `WebKit Safari and PWA research tests` job fails closed on a
  draft with the same message, and runs the full suite only for a ready pull
  request or a reusable production call.

GitHub treats a skipped job as a successful required check. The required `gui`
and WebKit checks therefore intentionally fail on drafts instead of being
skipped. No branch protection change is needed, and a draft cannot merge
without the full browser suites.

When a pull request becomes ready for review, the `ready_for_review` event runs
a fresh workflow against the current revision. All currently required browser
regression suites run against that revision, and the required checks can pass
only when the full suites succeed. A `converted_to_draft` event runs the draft
path again and fails closed, so a previous ready success cannot remain the
current result for the same revision. Pushing a new revision while ready runs
the full suites again through `synchronize`.

### Concurrency and cancellation

Preview workflows use a PR-scoped concurrency group keyed by workflow and pull
request number. A newer revision for the same pull request cancels the obsolete
run for that pull request and workflow. Unrelated pull requests use different
groups and are not cancelled.

Reusable calls from Full Release Regression target `master`, and Full Release
Regression sets `cancel-in-progress: false`. Production runs and the Production
release gate are never cancelled by this policy.

These preview workflows do not trigger on pushes or on pull requests targeting
`master`. This avoids duplicate execution after merge and during promotion PRs.

## Pull requests targeting master

Only promotion PRs from `preview` (or another reviewed release branch) target
`master`. Every PR targeting `master` runs **Full Release Regression**
automatically for `opened`, `synchronize`, `reopened`, `ready_for_review`, and
`converted_to_draft`. There is no label, PR-number, or branch-name exception.
Production jobs never skip because of draft status.

The full regression runs these checks once each:

- Full non-GUI Python regression (`Full non-GUI Python regression`)
- Full frontend Node regression (`Full frontend Node regression`)
- Firefox and Chrome integration tests (`Firefox and Chrome integration tests`)
- WebKit Safari and PWA research tests (`WebKit Safari and PWA research tests`)
- Dependency security audits (`Dependency security audits`)
- CKL and Naked Bible research integrity (`CKL and Naked Bible research
  integrity`)
- Production Docker runtime and security acceptance (`Production Docker runtime
  and security acceptance`)
- Reused Validate workflow (`Reuse Validate workflow`)
- Reused GUI tests workflow (`Reuse GUI tests workflow`)
- Reused Scripture Trails workflow (`Reuse Scripture Trails workflow`)

The reusable GUI tests workflow is called with `skip_webkit: true` so its WebKit
job does not run a second time. Its reusable call still runs both full GUI
suites through the `gui` gate; its WebKit check is covered by the full
regression WebKit job. The full regression WebKit job remains the single
full-regression Safari/PWA run. Standard Validate and GUI workflows do not run
directly for `master` PRs, and preview workflows do not run for `master` PRs.

### Production release gate

`Production release gate` is the fail-closed required status check for
`master`. It always runs and checks the result of every mandatory release job.
It passes only when every job result is exactly `success`. A failure,
cancellation, skip, missing result, or malformed result data fails the gate.

The gate itself does not deploy production. It permits an approved merge into
protected `master`; Vercel then deploys the merged commit automatically.

## Branch protection

Add these exact status check names in the repository ruleset or branch
protection for each protected branch:

- `preview`: `validate`, `gui`, `WebKit Safari and PWA research tests`
- `master`: `Production release gate`

Requiring `Production release gate` on `master` transitively requires every
full-regression job. Do not require path-filtered or workflow-specific checks
that can be skipped on unrelated PRs.

## CI profiling and optimization

Profiling of recent successful `gui.yml` runs (27-28 December 2026) found:

| Step or job | Observed range | Typical |
| --- | --- | --- |
| Full `gui` job before splitting | 31.4-55.8 min | ~40.7 min |
| Playwright Chromium migration tests | 4.4-8.7 min | ~7.9 min |
| Start app and Selenium services (Docker build and start) | 4.2-7.3 min | ~5.4 min |
| Ordered Selenium GUI gates | 22.1-34.3 min | ~26.4 min |
| WebKit research job | 2.2-22.4 min | ~3.0 min |
| Validate job | 1.8-2.3 min | ~2.1 min |

The measured changes in this policy are:

- Playwright Chromium and Selenium run as independent jobs. A ready preview PR
  wall-clock time for `gui` changes from the sequential sum (~41 min) to about
  the longer Selenium job (~33 min), saving roughly 8 min of wall-clock time.
  Total ready-PR runner minutes stay roughly level, with about 1 min of extra
  checkout and gate overhead; the concurrency benefit is shorter feedback time.
- Draft preview PRs replace the ~44 min full browser and WebKit work with
  Validate (~2 min) plus the smoke suite (~1.5-2 min). This saves roughly 40
  runner minutes per draft revision. The saving grows with each draft push.
- Python dependency caching is enabled for the GUI Playwright, smoke, and
  WebKit jobs through `actions/setup-python` (`cache: pip`) with the committed
  dependency files as the cache key. Dependency installation was only ~10-17 s
  per job, so this is a small, safe saving rather than a major source of time.
- Docker layer caching was investigated. The application image build is part of
  the ~5.4 min service startup and includes deterministic lexical and
  commentary seed data. It is not enabled in this change because it would
  require a new pinned build-cache action or external cache backend, large
  cache entries, and a measured cache hit rate before increasing CI
  consumption. It remains a follow-up candidate.

## Dependabot

`.github/dependabot.yml` retargets pip, npm, and GitHub Actions updates to
`preview`. Dependency PRs therefore receive the standard preview checks and
enter the normal promotion path.

## Vercel deployments

Vercel keeps automatic preview deployments for branches, including `preview`.
`vercel.json` enables automatic production deployment for `master`. The
protected `master` branch must pass the Production release gate before merge.
Vercel builds and deploys the merged commit through its Git integration.
No GitHub Actions workflow deploys production or requires Vercel credentials.

## Verification

Run the workflow contract tests locally:

```bash
python -m pytest -q \
  tests/test_full_release_regression_workflow.py \
  tests/test_release_management_workflows.py \
  tests/test_gui_ci_gate.py
```

Run other targeted checks from [local build and development](local-development.md)
and [testing](../tests/README.md). Do not weaken or bypass the release gate,
full regression, security tests, packaging checks, or Safari/PWA coverage.
