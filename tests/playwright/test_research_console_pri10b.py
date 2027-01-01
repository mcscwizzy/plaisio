"""Playwright Chromium coverage for the PRI10B guided Research Studio journey.

The suite uses an isolated local console server with synthetic demo state.
It never executes Freebuff, contacts external services, touches tracked data,
or publishes research. Screenshots are written to the ignored/artifacts area
or to docs/screenshots/research-console when explicitly requested.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Iterator
from urllib.parse import parse_qs, quote, urlparse

import pytest
import requests as requests_lib
from uvicorn import Config, Server

from framework.research.podcasts import FakeWorkerAdapter
from framework.research.podcasts.fingerprints import proposal_fingerprint
from framework.research.podcasts.security import safe_join
from tools.research_console.app import create_app
from tools.research_console.config import ConsoleConfig
from tools.research_console.demo import build_demo_workspace
from tools.research_console.service import ConsoleService
from tests.playwright.support import capture_screenshot, free_port, set_viewport

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]

ROOT = Path(__file__).resolve().parents[2]
OPERATOR_TOKEN = "playwright-operator-token"
REVIEWER_TOKEN = "playwright-reviewer-token"


def _wait_console_health(base_url: str, timeout: float = 30) -> None:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            response = requests_lib.get(f"{base_url}/healthz", timeout=2)
            response.raise_for_status()
            if response.json().get("status") == "ok":
                return
        except Exception as exc:  # pragma: no cover - startup timing varies
            last_error = exc
            time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {base_url}/healthz") from last_error


@pytest.fixture
def console_server_pri10b(tmp_path: Path) -> Iterator[dict[str, Any]]:
    port = free_port()
    config = ConsoleConfig.build(
        root=ROOT,
        state_dir=tmp_path / "state",
        host="127.0.0.1",
        port=port,
        operator_token=OPERATOR_TOKEN,
        reviewer_token=REVIEWER_TOKEN,
        demo=True,
    )
    build_demo_workspace(config, rebuild=True)
    app = create_app(config)
    base_url = f"http://127.0.0.1:{port}"
    server = Server(
        Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        _wait_console_health(base_url)
        yield {
            "base_url": base_url,
            "config": config,
            "operator_token": OPERATOR_TOKEN,
            "reviewer_token": REVIEWER_TOKEN,
        }
    finally:
        server.should_exit = True
        thread.join(timeout=30)
        if thread.is_alive():
            raise RuntimeError("PRI10B Research Console Playwright server did not stop")


def _login(page, base_url: str, token: str) -> None:
    page.goto(f"{base_url}/login", wait_until="load")
    page.locator("#token").fill(token)
    page.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/")
    expect(page.locator('[data-testid="demo-banner"]')).to_be_visible()


def _sign_out(page, base_url: str) -> None:
    page.goto(f"{base_url}/", wait_until="load")
    page.locator('form[action="/logout"] button').click()
    page.wait_for_url(f"{base_url}/login*")


def _job_id_from_url(page) -> str:
    query = parse_qs(urlparse(page.url).query)
    assert query.get("job_id"), page.url
    return query["job_id"][0]


def _worker_assignment(config: ConsoleConfig, service: ConsoleService, job_id: str) -> dict[str, Any]:
    view = service.worker_view(job_id=job_id)
    session = view["selected"]["selected_session"]
    assert session is not None
    path = safe_join(config.state_dir, *str(session["assignment_relpath"]).split("/"))
    return json.loads(path.read_text(encoding="utf-8"))


def _create_synthetic_proposal(config: ConsoleConfig, service: ConsoleService, job_id: str) -> str:
    """Write one complete synthetic proposal file into the job inbox."""

    worker = service.worker_view(job_id=job_id)
    adapter = str(worker["selected"]["job"].get("worker_adapter") or "fake")
    assignment = _worker_assignment(config, service, job_id)
    emitted = FakeWorkerAdapter().run_session(assignment, state_root=config.state_dir)
    assert emitted["emitted_count"] == 1
    file_name = emitted["emitted"][0]["file_name"]
    if adapter != FakeWorkerAdapter.adapter_id:
        # The synthetic smoke job uses the documented Freebuff adapter. Match it
        # and recompute the canonical proposal hash so validation accepts it.
        path = safe_join(config.state_dir, "inbox", job_id, file_name)
        proposal = json.loads(path.read_text(encoding="utf-8"))
        proposal["session"]["worker_adapter"] = adapter
        proposal_sha = proposal_fingerprint(proposal)
        proposal["proposal_sha256"] = proposal_sha
        for observation in proposal.get("observations") or []:
            provenance = observation.get("provenance") if isinstance(observation, dict) else None
            if isinstance(provenance, dict):
                provenance["proposal_sha256"] = proposal_sha
        path.write_text(json.dumps(proposal, indent=2), encoding="utf-8")
    return file_name


def _track_navigations(page) -> list[str]:
    navigations: list[str] = []

    def record(frame) -> None:
        if frame == page.main_frame:
            navigations.append(frame.url)

    page.on("framenavigated", record)
    return navigations


def _assert_no_overflow(page, label: str) -> None:
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (label, metrics)


def _capture(page, screenshots_dir: Path, viewport_name: str, slug: str, *, anchor: str | None = None) -> Path:
    if anchor:
        page.locator(anchor).first.scroll_into_view_if_needed()
    path = screenshots_dir / f"pri10b-{viewport_name}-{slug}.png"
    return capture_screenshot(page, path)


def _run_guided_journey(
    page,
    server: dict[str, Any],
    artifacts_dir: Path,
    viewport_name: str,
) -> list[Path]:
    base_url = server["base_url"]
    config: ConsoleConfig = server["config"]
    service = ConsoleService(config)
    capture_requested = os.environ.get("BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS") == "1"
    screenshots_dir = (
        ROOT / "docs" / "screenshots" / "research-console"
        if capture_requested
        else artifacts_dir / "research-console"
    )
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    if viewport_name == "mobile":
        set_viewport(page, 390, 844, mobile=True)
    else:
        set_viewport(page, 1440, 900)

    captured: list[Path] = []
    _login(page, base_url, OPERATOR_TOKEN)

    # 1. Dashboard: Continue Research and actionable work.
    expect(page.locator("h1")).to_have_text("Dashboard")
    expect(page.locator('[data-testid="dashboard-continue"]')).to_be_visible()
    expect(page.locator('[data-testid="dashboard-continue"]')).to_contain_text("Continue Research")
    expect(page.locator('[data-testid="demo-banner"]')).to_be_visible()
    nav_labels = [
        page.locator(".primary-nav a").nth(index).inner_text()
        for index in range(page.locator(".primary-nav a").count())
    ]
    assert nav_labels == ["Dashboard", "Podcasts", "Research", "Review", "Publish", "Settings"]
    _assert_no_overflow(page, f"{viewport_name}-dashboard")
    captured.append(_capture(page, screenshots_dir, viewport_name, "dashboard"))

    # 2. Podcasts: searchable source cards, season grouping, rights and progress.
    page.goto(f"{base_url}/podcasts", wait_until="load")
    expect(page.locator("h1")).to_have_text("Podcasts")
    expect(page.locator('[data-testid="source-card"]').first).to_be_visible()
    expect(page.locator('[data-testid="season-group"]').first).to_be_visible()
    expect(page.locator('[data-testid="readonly-source-card"]')).to_be_visible()
    page.locator("#podcast-query").fill("workshop")
    page.locator('[data-testid="podcast-search"] button[type="submit"]').click()
    page.wait_for_url(f"{base_url}/podcasts?q=workshop*")
    expect(page.locator('[data-testid="source-card"]').first).to_be_visible()
    page.goto(f"{base_url}/podcasts", wait_until="load")
    expect(page.locator('[data-testid="source-card"]').first).to_be_visible()
    _assert_no_overflow(page, f"{viewport_name}-podcasts")
    captured.append(_capture(page, screenshots_dir, viewport_name, "podcasts"))

    # Select one synthetic episode and start a guided research batch.
    source = page.locator(
        'article[data-testid="source-card"]:has(#source-heading-pri5-workshop)'
    )
    source.locator("details.selection-details summary").click()
    form = source.locator('form[data-testid="research-select-form"]')
    form.locator('input[name="episode_ids"][value="pri5-workshop:ep-unanchored"]').check()
    form.locator('select[name="adapter"]').select_option("fake")
    form.get_by_role("button", name="Start research batch").click()
    page.wait_for_url(f"{base_url}/research?job_id=*notice=job_created*")
    job_id = _job_id_from_url(page)
    expect(page.locator('[data-testid="workflow-state"]')).to_have_attribute(
        "data-state", "prepare_research"
    )
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Research batch created")
    _assert_no_overflow(page, f"{viewport_name}-research-prepare")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "research-prepare",
            anchor='[data-testid="workflow-state"]',
        )
    )

    # 3. Prepare Research -> Run Freebuff with Copy Prompt and documented launch command.
    page.get_by_role("button", name="Prepare research prompt", exact=True).click()
    page.wait_for_url(f"{base_url}/research?job_id={job_id}&notice=prompt_generated")
    expect(page.locator('[data-testid="workflow-state"]')).to_have_attribute(
        "data-state", "run_freebuff"
    )
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Worker prompt generated")
    run_section = page.locator('[data-testid="run-freebuff"]')
    expect(run_section).to_be_visible()
    prompt_text = run_section.locator("#research-prompt-text").input_value()
    assert job_id in prompt_text
    expect(run_section.locator("#terminal-command")).to_have_value("freebuff --cwd .")
    assert "never executes Freebuff" in run_section.inner_text()
    assert "does not prove" in run_section.inner_text()
    _assert_no_overflow(page, f"{viewport_name}-research-run")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "research-run",
            anchor='#run-freebuff-heading',
        )
    )

    run_section.get_by_role("button", name="Copy Prompt").click()
    expect(page.locator("#research-copy-status")).to_contain_text("Prompt copied to clipboard.")
    assert page.evaluate("() => navigator.clipboard.readText()") == prompt_text
    expect(run_section.locator('[data-testid="prompt-details"]')).not_to_have_attribute("open", "")
    expect(run_section.locator('[data-testid="technical-instructions"]')).not_to_have_attribute("open", "")
    run_section.locator('[data-testid="technical-instructions"] > summary').click()
    run_section.get_by_role("button", name="Copy launch command").click()
    expect(page.locator("#terminal-copy-status")).to_contain_text(
        "Launch command copied to clipboard."
    )
    assert page.evaluate("() => navigator.clipboard.readText()") == "freebuff --cwd ."

    # Bounded read-only polling stops at its configured limit and never imports.
    poll_box = page.locator('[data-testid="proposal-poll"]')
    expect(poll_box.locator('[data-testid="poll-status"]')).to_be_visible()
    poll_requests: list[str] = []

    def record_poll(request) -> None:
        if "/research/poll" in request.url:
            poll_requests.append(request.url)

    page.on("request", record_poll)
    poll_box.evaluate(
        "(el) => { el.setAttribute('data-poll-limit', '2'); el.setAttribute('data-poll-interval', '80'); }"
    )
    poll_box.locator("[data-poll-start]").click()
    expect(poll_box.locator('[data-testid="poll-status"]')).to_contain_text(
        "stopped after 2 checks"
    )
    page.remove_listener("request", record_poll)
    assert len(poll_requests) == 2
    assert service.queue_service().queue.get_job(job_id)["status"] == "running"
    assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0

    # Simulate the operator-attended Freebuff result by writing one complete synthetic proposal.
    file_name = _create_synthetic_proposal(config, service, job_id)

    # 4. Import Results: polling detects the file and transitions live, without reload.
    navigations = _track_navigations(page)
    page.locator('[data-testid="proposal-poll"] [data-poll-start]').click()
    expect(page.locator('[data-testid="workflow-state"]')).to_have_attribute(
        "data-state", "import_results", timeout=10000
    )
    expect(page.locator('form[action="/research/' + job_id + '/ingest"]')).to_be_visible()
    expect(page.locator('[data-testid="poll-status"]')).to_contain_text(
        "proposal JSON file(s) waiting"
    )
    expect(page.locator('[data-testid="proposal-poll"]')).to_contain_text(file_name)
    expect(page.locator('[data-testid="current-step-indicator"]')).to_contain_text(
        "Step 4 of 5"
    )
    assert navigations == [], "polling transition must not navigate or reload"
    # Polling detected the file, but ingestion remains a separate explicit action.
    assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0
    _assert_no_overflow(page, f"{viewport_name}-research-import")
    captured.append(_capture(page, screenshots_dir, viewport_name, "research-import"))
    page.get_by_role("button", name="Import completed proposals", exact=True).click()
    page.wait_for_url(f"{base_url}/research?job_id={job_id}&notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 1")
    expect(page.locator('[data-testid="workflow-state"]')).to_have_attribute(
        "data-state", "review_observations"
    )
    expect(page.locator('[data-testid="next-action-link"]')).to_contain_text("Review observations")
    _assert_no_overflow(page, f"{viewport_name}-research-review")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "research-review",
            anchor='[data-testid="workflow-state"]',
        )
    )

    service.backend().sync_observations()
    observation = next(
        item
        for item in service.backend().review_queue()["items"]
        if item["episode_id"] == "pri5-workshop:ep-unanchored"
    )
    observation_id = str(observation["observation_id"])
    assert observation["review_state"] == "pending"

    # 5. Editorial Review as a named human reviewer.
    _sign_out(page, base_url)
    _login(page, base_url, REVIEWER_TOKEN)
    page.goto(f"{base_url}/review?source_id=pri5-workshop&pending_only=yes", wait_until="load")
    expect(page.locator('[data-testid="observation-card"]').first).to_be_visible()
    expect(page.locator('[data-testid="observation-claim"]').first).to_be_visible()
    _assert_no_overflow(page, f"{viewport_name}-review-list")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "review-list",
            anchor='[data-testid="observation-card"]',
        )
    )

    page.goto(
        f"{base_url}/review?observation_id={quote(observation_id, safe='')}",
        wait_until="load",
    )
    detail = page.locator('[data-testid="observation-detail"]')
    expect(detail).to_be_visible()
    expect(detail.locator('[data-testid="observation-text"]')).to_be_visible()
    expect(detail.locator('[data-testid="observation-conflicts"]')).to_be_visible()
    expect(detail.get_by_text("Raw identifiers and provenance diagnostics")).to_be_visible()
    expect(detail.get_by_role("link", name="Approve…")).to_be_visible()
    expect(detail.get_by_role("link", name="Edit…")).to_be_visible()
    expect(detail.get_by_role("link", name="Reject…")).to_be_visible()
    expect(detail.get_by_role("link", name="Withhold…")).to_be_visible()
    _assert_no_overflow(page, f"{viewport_name}-review-detail")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "review-detail",
            anchor='#observation-heading',
        )
    )
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "review-detail-conflicts",
            anchor='[data-testid="observation-conflicts"]',
        )
    )

    # 6. Publish: plain-language readiness checklist and missing decisions.
    page.goto(
        f"{base_url}/publish?source_id=pri5-workshop&channel=community_beta",
        wait_until="load",
    )
    expect(page.locator('[data-testid="publish-readiness"]')).to_be_visible()
    expect(page.locator('[data-testid="publish-checklist"]')).to_be_visible()
    expect(page.locator('[data-testid="publish-missing"]')).to_be_visible()
    expect(page.locator('[data-testid="publish-git-actions"]')).to_be_visible()
    expect(page.locator('[data-testid="publish-readiness"]')).to_contain_text("Not ready yet")
    _assert_no_overflow(page, f"{viewport_name}-publish")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "publish",
            anchor='[data-testid="publish-missing"]',
        )
    )

    # 7. Settings and guided synthetic smoke-test screen (operator).
    _sign_out(page, base_url)
    _login(page, base_url, OPERATOR_TOKEN)
    page.goto(f"{base_url}/settings", wait_until="load")
    expect(page.locator("h1")).to_have_text("Settings")
    expect(
        page.get_by_role("link", name="Synthetic Smoke Test", exact=True)
    ).to_be_visible()
    _assert_no_overflow(page, f"{viewport_name}-settings")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "settings",
            anchor='[data-testid="settings-advanced-tools"]',
        )
    )

    page.goto(f"{base_url}/settings/smoke", wait_until="load")
    expect(page.locator("h1")).to_have_text("Synthetic Smoke Test")
    expect(page.locator('[data-testid="smoke-workspace"]')).to_contain_text(
        "Synthetic demo workspace"
    )
    for step in ("prepare", "prompt", "run", "ingest", "verify", "outcome"):
        expect(page.locator(f'[data-testid="smoke-step-{step}"]')).to_be_visible()
    _assert_no_overflow(page, f"{viewport_name}-smoke")
    captured.append(_capture(page, screenshots_dir, viewport_name, "smoke"))

    prepare_form = page.locator('form[action="/settings/smoke/prepare"]')
    prepare_form.locator("#smoke-prepare-human").fill("Operator One")
    prepare_form.locator("[data-confirm-checkbox]").check()
    prepare_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{base_url}/settings/smoke?job_id=*notice=synthetic_smoke_prepared*")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Isolated synthetic Freebuff smoke job prepared"
    )
    expect(page.locator('[data-testid="smoke-duplicate-warning"]')).to_be_visible()
    expect(page.locator('input[name="allow_unfinished_duplicate"]')).to_be_visible()
    expect(page.locator('[data-testid="smoke-step-prompt"]')).to_contain_text("Copy Prompt")
    assert OPERATOR_TOKEN not in page.content()
    _assert_no_overflow(page, f"{viewport_name}-smoke-prepared")
    captured.append(
        _capture(
            page,
            screenshots_dir,
            viewport_name,
            "smoke-prepared",
            anchor='[data-testid="smoke-step-prompt"]',
        )
    )

    for path in captured:
        assert path.is_file() and path.stat().st_size > 0, path
    if capture_requested:
        assert all(
            (ROOT / "docs" / "screenshots" / "research-console" / path.name).is_file()
            for path in captured
        )
    return captured


def test_pri10b_complete_guided_journey_desktop(page, console_server_pri10b, artifacts_dir):
    captured = _run_guided_journey(page, console_server_pri10b, artifacts_dir, "desktop")
    assert len(captured) == 13


def test_pri10b_complete_guided_journey_mobile(page, console_server_pri10b, artifacts_dir):
    captured = _run_guided_journey(page, console_server_pri10b, artifacts_dir, "mobile")
    assert len(captured) == 13


def _select_research_job(page, base_url: str) -> str:
    page.goto(f"{base_url}/podcasts", wait_until="load")
    source = page.locator(
        'article[data-testid="source-card"]:has(#source-heading-pri5-workshop)'
    )
    source.locator("details.selection-details summary").click()
    form = source.locator('form[data-testid="research-select-form"]')
    form.locator('input[name="episode_ids"][value="pri5-workshop:ep-unanchored"]').check()
    form.locator('select[name="adapter"]').select_option("fake")
    form.get_by_role("button", name="Start research batch").click()
    page.wait_for_url(f"{base_url}/research?job_id=*notice=job_created*")
    job_id = _job_id_from_url(page)
    page.get_by_role("button", name="Prepare research prompt", exact=True).click()
    page.wait_for_url(f"{base_url}/research?job_id={job_id}&notice=prompt_generated")
    return job_id


def test_pri10b_polling_detects_and_imports_without_reload(page, console_server_pri10b):
    """Empty inbox -> synthetic proposal -> poll detects -> explicit import, no reload."""

    base_url = console_server_pri10b["base_url"]
    config: ConsoleConfig = console_server_pri10b["config"]
    service = ConsoleService(config)
    set_viewport(page, 1440, 900)
    _login(page, base_url, OPERATOR_TOKEN)
    job_id = _select_research_job(page, base_url)

    state_box = page.locator('[data-testid="workflow-state"]')
    expect(state_box).to_have_attribute("data-state", "run_freebuff")
    expect(state_box.locator("#workflow-state-heading")).to_have_text("Awaiting Freebuff results")
    expect(page.locator('[data-testid="job-status-badge"]')).to_have_text(
        "Awaiting Freebuff results"
    )
    expect(page.locator('[data-testid="waiting-for-proposals"]')).to_be_visible()
    expect(page.locator('[data-testid="next-action"] form[action$="/ingest"]')).to_have_count(0)
    poll_box = page.locator('[data-testid="proposal-poll"]')
    expect(poll_box).to_contain_text("No proposal files are waiting in the inbox.")

    navigations = _track_navigations(page)
    poll_box.evaluate(
        "(el) => { el.setAttribute('data-poll-limit', '40'); el.setAttribute('data-poll-interval', '150'); }"
    )
    poll_box.locator("[data-poll-start]").click()
    file_name = _create_synthetic_proposal(config, service, job_id)

    expect(state_box).to_have_attribute("data-state", "import_results", timeout=10000)
    expect(state_box.locator("#workflow-state-heading")).to_have_text("Import results")
    expect(page.locator('[data-testid="current-step-indicator"]')).to_contain_text("Step 4 of 5")
    import_button = page.locator('[data-testid="next-action"]').get_by_role(
        "button", name="Import completed proposals", exact=True
    )
    expect(import_button).to_be_visible()
    expect(poll_box.locator('[data-testid="poll-status"]')).to_contain_text(
        "proposal JSON file(s) waiting"
    )
    expect(poll_box).to_contain_text(file_name)
    expect(page.locator('[data-testid="waiting-for-proposals"]')).to_be_hidden()
    assert navigations == [], "detection must not reload or navigate the page"
    assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0

    import_button.click()
    page.wait_for_url(f"{base_url}/research?job_id={job_id}&notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 1")
    expect(page.locator('[data-testid="workflow-state"]')).to_have_attribute(
        "data-state", "review_observations"
    )
    assert len(navigations) == 1 and "notice=proposals_ingested" in navigations[0]


def test_pri10b_smoke_polling_detects_and_shows_import_without_reload(page, console_server_pri10b):
    """Synthetic smoke screen: empty inbox -> proposal -> poll shows Import, no reload."""

    base_url = console_server_pri10b["base_url"]
    config: ConsoleConfig = console_server_pri10b["config"]
    service = ConsoleService(config)
    set_viewport(page, 1440, 900)
    _login(page, base_url, OPERATOR_TOKEN)
    page.goto(f"{base_url}/settings/smoke", wait_until="load")
    prepare_form = page.locator('form[action="/settings/smoke/prepare"]')
    prepare_form.locator("#smoke-prepare-human").fill("Operator One")
    prepare_form.locator("[data-confirm-checkbox]").check()
    prepare_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{base_url}/settings/smoke?job_id=*notice=synthetic_smoke_prepared*")
    job_id = _job_id_from_url(page)

    expect(page.locator('[data-testid="smoke-job-status"]')).to_have_text(
        "Awaiting Freebuff results"
    )
    expect(page.locator('[data-testid="smoke-prompt-details"]')).not_to_have_attribute("open", "")
    expect(page.locator('[data-testid="smoke-session-metadata"]')).not_to_have_attribute(
        "open", ""
    )
    expect(page.locator('[data-testid="smoke-technical-instructions"]')).not_to_have_attribute(
        "open", ""
    )
    import_button = page.locator('[data-smoke-import-button]')
    expect(import_button).to_be_hidden()
    expect(page.locator('[data-testid="smoke-proposal-poll"]')).to_contain_text(
        "No proposal files are waiting yet."
    )

    navigations = _track_navigations(page)
    smoke_poll = page.locator('[data-testid="smoke-proposal-poll"]')
    smoke_poll.evaluate(
        "(el) => { el.setAttribute('data-poll-limit', '40'); el.setAttribute('data-poll-interval', '150'); }"
    )
    smoke_poll.locator("[data-poll-start]").click()
    file_name = _create_synthetic_proposal(config, service, job_id)

    expect(import_button).to_be_visible(timeout=10000)
    expect(page.locator('[data-testid="smoke-step-ingest"]')).to_have_class(
        "card smoke-step smoke-step-current"
    )
    expect(smoke_poll.locator('[data-testid="smoke-poll-status"]')).to_contain_text(
        "proposal JSON file(s) waiting"
    )
    expect(smoke_poll).to_contain_text(file_name)
    expect(page.locator('[data-testid="smoke-waiting"]')).to_be_hidden()
    assert navigations == [], "smoke detection must not reload or navigate the page"
    assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0

    import_button.click()
    page.wait_for_url(f"{base_url}/settings/smoke?job_id=*notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 1")
    assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 1
