"""Playwright Chromium coverage for the private local PLAISIO Research Console.

The suite starts an isolated local server with synthetic demo state on a
temporary directory. It never touches tracked research data, CKL scholarship,
public runtime packages, or the public PLAISIO web app.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Iterator
from urllib.parse import quote

import pytest
import requests as requests_lib
from uvicorn import Config, Server

from framework.research.podcasts import FakeWorkerAdapter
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
DEMO_OBSERVATION_DUPLICATE = (
    "pri5-workshop:obs:pri5-pri5-workshop-ep-duplicate-a-c0-explicit-1"
)

PRIMARY_PAGES = [
    ("overview", "/", "Overview", "operator"),
    ("registry", "/registry", "Podcast Registry", "operator"),
    ("episodes", "/episodes?source_id=pri5-workshop", "Episodes", "operator"),
    ("queue", "/queue", "Job Queue", "operator"),
    ("worker", "/worker?job_id=job-000003", "Worker Manager", "operator"),
    (
        "review",
        "/review?observation_id=" + quote(DEMO_OBSERVATION_DUPLICATE, safe=""),
        "Editorial Review",
        "reviewer",
    ),
    ("quality", "/quality", "Research Quality", "reviewer"),
    ("rights", "/rights?source_id=pri5-workshop", "Rights Management", "reviewer"),
    (
        "publication",
        "/publication?source_id=pri5-workshop&channel=community_beta",
        "Publication",
        "reviewer",
    ),
    (
        "prompts",
        "/prompts?template_id=research-extraction-pri5",
        "Prompt Manager",
        "operator",
    ),
    ("settings", "/settings", "Settings", "operator"),
]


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
def console_server(tmp_path: Path) -> Iterator[dict[str, Any]]:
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
            raise RuntimeError("Research Console Playwright server did not stop")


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


def _worker_assignment(config: ConsoleConfig, service: ConsoleService, job_id: str) -> dict[str, Any]:
    view = service.worker_view(job_id=job_id)
    session = view["selected"]["selected_session"]
    assert session is not None
    path = safe_join(config.state_dir, *str(session["assignment_relpath"]).split("/"))
    return json.loads(path.read_text(encoding="utf-8"))


def _job_id_from_url(page) -> str:
    from urllib.parse import parse_qs, urlparse

    query = parse_qs(urlparse(page.url).query)
    assert query.get("job_id"), page.url
    return query["job_id"][0]


# ---------------------------------------------------------------------------
# Screenshots and navigation


def test_console_primary_pages_keyboard_navigation_and_screenshots(
    page, console_server, artifacts_dir
):
    base_url = console_server["base_url"]
    capture_requested = os.environ.get("BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS") == "1"
    screenshots_dir = (
        ROOT / "docs" / "screenshots" / "research-console"
        if capture_requested
        else artifacts_dir / "research-console"
    )
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    # Anonymous access redirects to login; bad token shows a clear error.
    page.goto(f"{base_url}/", wait_until="load")
    assert "/login?next=" in page.url, page.url
    page.locator("#token").fill("not-the-token")
    page.locator("button[type='submit']").click()
    expect(page.locator('[data-testid="login-error"]')).to_contain_text(
        "Invalid local console token"
    )

    _login(page, base_url, OPERATOR_TOKEN)
    # Keyboard access: skip link is the first focusable element and points to main.
    page.goto(f"{base_url}/", wait_until="load")
    page.keyboard.press("Tab")
    skip = page.locator("a.skip-link")
    expect(skip).to_be_focused()
    assert skip.get_attribute("href") == "#main-content"
    expect(page.locator('[data-testid="demo-banner"]')).to_contain_text("Synthetic demo workspace")
    expect(page.locator('[data-testid="demo-banner"]')).to_contain_text(
        "Isolated synthetic demonstration workspace"
    )
    expect(page.locator('[data-testid="stat-sources"]')).to_be_visible()
    expect(page.locator('[data-testid="stat-jobs"]')).to_be_visible()
    expect(page.locator('[data-testid="stat-review"]')).to_be_visible()
    expect(page.locator('[data-testid="stat-errors"]')).to_be_visible()
    nav_links = page.locator(".primary-nav a")
    assert nav_links.count() == 12
    nav_labels = [nav_links.nth(index).inner_text() for index in range(nav_links.count())]
    assert nav_labels == [
        "Overview",
        "Podcast Registry",
        "Episodes",
        "Job Queue",
        "Worker Manager",
        "Editorial Review",
        "Research Quality",
        "Rights Management",
        "Publication",
        "Git Publication",
        "Prompt Manager",
        "Settings",
    ]
    # Every primary nav link can receive keyboard focus.
    for index in range(nav_links.count()):
        link = nav_links.nth(index)
        link.focus()
        expect(link).to_be_focused()

    captured: dict[str, Path] = {}

    def capture_role_pages(role: str, viewport_name: str, width: int, height: int) -> None:
        set_viewport(page, width, height, mobile=viewport_name == "mobile")
        for slug, path, heading, page_role in PRIMARY_PAGES:
            if page_role != role:
                continue
            page.goto(f"{base_url}{path}", wait_until="load")
            expect(page.locator("h1")).to_contain_text(heading)
            expect(page.locator('[data-testid="demo-banner"]')).to_be_visible()
            active = page.locator('.primary-nav a[aria-current="page"]')
            expect(active).to_have_count(1)
            metrics = page.evaluate(
                "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
            )
            assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (role, viewport_name, slug, metrics)
            screenshot_path = screenshots_dir / f"pri7-{viewport_name}-{slug}.png"
            capture_screenshot(page, screenshot_path)
            captured[f"{viewport_name}-{slug}"] = screenshot_path

    capture_role_pages("operator", "desktop", 1440, 900)
    capture_role_pages("operator", "mobile", 390, 844)
    _sign_out(page, base_url)
    _login(page, base_url, REVIEWER_TOKEN)
    capture_role_pages("reviewer", "desktop", 1440, 900)
    capture_role_pages("reviewer", "mobile", 390, 844)
    assert len(captured) == 22
    assert all(path.is_file() and path.stat().st_size > 0 for path in captured.values())
    if capture_requested:
        assert all(
            (ROOT / "docs" / "screenshots" / "research-console" / path.name).is_file()
            for path in captured.values()
        )


# ---------------------------------------------------------------------------
# Operator-attended worker workflow


def test_console_ui_enqueue_prompt_copy_interruption_continuation_and_ingest(
    page, console_server
):
    base_url = console_server["base_url"]
    config: ConsoleConfig = console_server["config"]
    service = ConsoleService(config)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])

    _login(page, base_url, OPERATOR_TOKEN)

    # Select two normalized episodes and start a research batch from Episodes.
    page.goto(f"{base_url}/episodes?source_id=pri5-workshop", wait_until="load")
    expect(page.locator('[data-testid="episode-card"]').first).to_be_visible()
    enqueue_details = page.locator("details:has(select#adapter_pri5-workshop)")
    enqueue_details.locator("summary").click()
    enqueue_form = page.locator("form:has(select#adapter_pri5-workshop)")
    enqueue_form.locator(
        'input[name="episode_ids"][value="pri5-workshop:ep-conflict"]'
    ).check()
    enqueue_form.locator(
        'input[name="episode_ids"][value="pri5-workshop:ep-duplicate-a"]'
    ).check()
    enqueue_form.locator('select[name="adapter"]').select_option("fake")
    enqueue_form.locator('input[name="batch_size"]').fill("2")
    enqueue_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/worker?job_id=job-000011*")
    job_id = _job_id_from_url(page)
    assert job_id == "job-000011"
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Research batch created")
    expect(page.locator('[data-testid="worker-job"]')).to_contain_text(job_id)

    # First prompt generation for this job.
    page.get_by_role("button", name="Generate prompt", exact=True).click()
    page.wait_for_url(f"{base_url}/worker?job_id={job_id}&notice=prompt_generated")
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Worker prompt generated")
    prompt_box = page.locator("#prompt-text")
    expect(prompt_box).to_be_visible()
    prompt_text = prompt_box.input_value()
    assert job_id in prompt_text
    assert "ep-conflict" in prompt_text and "ep-duplicate-a" in prompt_text

    # Copy Prompt writes the exact prompt to the clipboard and reports status.
    page.get_by_role("button", name="Copy Prompt").click()
    expect(page.locator("#copy-status")).to_contain_text("Prompt copied to clipboard.")
    clipboard_text = page.evaluate("() => navigator.clipboard.readText()")
    assert clipboard_text == prompt_text

    # Simulate an interrupted operator-attended run with one complete proposal.
    assignment = _worker_assignment(config, service, job_id)
    assert len(assignment["assigned_episodes"]) == 2
    emitted = FakeWorkerAdapter(
        behavior={"interrupt_after": 1, "leave_partial": True}
    ).run_session(assignment, state_root=config.state_dir)
    assert emitted["interrupted"] is True
    assert emitted["emitted_count"] == 1
    page.reload(wait_until="load")
    inbox = page.locator('article[aria-labelledby="inbox-heading"]')
    expect(inbox.locator("table")).to_contain_text("proposal JSON")
    expect(inbox).to_contain_text(".json.tmp")
    page.get_by_role("button", name="Detect and ingest proposals").click()
    page.wait_for_url(f"{base_url}/worker?job_id={job_id}&notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 1")
    expect(page.locator("body")).to_contain_text("Remaining work (1)")
    expect(page.locator('[data-testid="worker-job"]')).to_contain_text("1 completed")
    expect(page.locator('[data-testid="worker-job"]')).to_contain_text("1 remaining")

    # Continuation prompt requires explicit operator confirmation via checkbox.
    continuation_form = page.locator(f'form[action="/worker/{job_id}/prompt"]')
    continuation_submit = continuation_form.locator("[data-confirm-submit]")
    expect(continuation_submit).to_be_disabled()
    continuation_form.locator("[data-confirm-checkbox]").check()
    expect(continuation_submit).to_be_enabled()
    continuation_submit.click()
    page.wait_for_url(f"{base_url}/worker?job_id={job_id}&notice=prompt_generated")
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Worker prompt generated")
    continuation_text = page.locator("#prompt-text").input_value()
    assert "ep-duplicate-a" in continuation_text
    assert "ep-conflict" not in continuation_text
    second_assignment = _worker_assignment(config, service, job_id)
    assert [entry["episode_id"] for entry in second_assignment["assigned_episodes"]] == [
        "pri5-workshop:ep-duplicate-a"
    ]

    # Complete the continuation and ingest the remaining proposal.
    FakeWorkerAdapter().run_session(second_assignment, state_root=config.state_dir)
    page.reload(wait_until="load")
    page.get_by_role("button", name="Detect and ingest proposals").click()
    page.wait_for_url(f"{base_url}/worker?job_id={job_id}&notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 1")
    expect(page.locator("body")).to_contain_text("Remaining work (0)")
    expect(page.locator('[data-testid="worker-job"]')).to_contain_text("completed")
    expect(page.locator('[data-testid="worker-job"]')).to_contain_text("2 completed")

    # Re-ingesting completed proposal files is idempotent and reports duplicates.
    page.get_by_role("button", name="Detect and ingest proposals").click()
    page.wait_for_url(f"{base_url}/worker?job_id={job_id}&notice=proposals_ingested*")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("duplicates 2")
    expect(page.locator('[data-testid="ingest-summary"]')).to_contain_text("accepted 0")


def test_console_ui_queue_controls_prompts_settings_and_backup_restore(
    page, console_server
):
    base_url = console_server["base_url"]
    _login(page, base_url, OPERATOR_TOKEN)

    # Job Queue: resume a paused job, pause it again, then cancel with confirmation.
    page.goto(f"{base_url}/queue?job_id=job-000005", wait_until="load")
    expect(page.locator('[data-testid="job-detail"]')).to_contain_text("paused")
    page.get_by_role("button", name="Resume job").click()
    page.wait_for_url(f"{base_url}/queue?job_id=job-000005&notice=job_resume")
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Job resumed to pending")
    pause_form = page.locator('form[action="/queue/job-000005/pause"]')
    pause_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/queue?job_id=job-000005&notice=job_pause")
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Job pause action completed")
    page.goto(f"{base_url}/queue?job_id=job-000010", wait_until="load")
    cancel_form = page.locator('form[action="/queue/job-000010/cancel"]')
    expect(cancel_form.locator("[data-confirm-submit]")).to_be_disabled()
    cancel_form.locator('textarea[name="reason"]').fill("Synthetic Playwright cancellation")
    cancel_form.locator("[data-confirm-checkbox]").check()
    expect(cancel_form.locator("[data-confirm-submit]")).to_be_enabled()
    cancel_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{base_url}/queue?job_id=job-000010&notice=job_cancel")
    expect(page.locator('[data-testid="notice"]')).to_contain_text("Job cancelled")
    expect(page.locator('[data-testid="job-detail"]')).to_contain_text("cancelled")

    # Prompt Manager: create v2, activate, then roll back to v1.
    page.goto(
        f"{base_url}/prompts?template_id=research-extraction-pri5",
        wait_until="load",
    )
    create_form = page.locator(
        'form[action="/prompts/research-extraction-pri5/versions"]'
    )
    original_content = create_form.locator('textarea[name="content"]').input_value()
    create_form.locator('input[name="reviewer_id"]').fill("Operator One")
    create_form.locator('input[name="change_reason"]').fill("Synthetic Playwright v2")
    create_form.locator('textarea[name="content"]').fill(
        original_content + "\n\nSynthetic Playwright version 2 note."
    )
    create_form.locator("button[type='submit']").click()
    page.wait_for_url(
        f"{base_url}/prompts?template_id=research-extraction-pri5&version=2&notice=version_created"
    )
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "New inactive prompt template version saved"
    )
    expect(page.locator('[data-testid="prompt-content"]')).to_contain_text(
        "Synthetic Playwright version 2 note."
    )
    activate_form = page.locator(
        'form[action="/prompts/research-extraction-pri5/activate"]'
    )
    activate_form.locator('input[name="reviewer_id"]').fill("Operator One")
    expect(activate_form.locator("[data-confirm-submit]")).to_be_disabled()
    activate_form.locator("[data-confirm-checkbox]").check()
    activate_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(
        f"{base_url}/prompts?template_id=research-extraction-pri5&version=2&notice=template_activated"
    )
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Prompt template version activated"
    )
    expect(page.locator("body")).to_contain_text("Version 2 is already active")
    rollback_form = page.locator(
        'form[action="/prompts/research-extraction-pri5/rollback"]'
    )
    rollback_form.locator('select[name="version"]').select_option("1")
    rollback_form.locator('input[name="reason"]').fill("Synthetic Playwright rollback")
    rollback_form.locator('input[name="reviewer_id"]').fill("Operator One")
    rollback_form.locator("[data-confirm-checkbox]").check()
    rollback_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(
        f"{base_url}/prompts?template_id=research-extraction-pri5&version=1&notice=template_rolled_back"
    )
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Prompt template rolled back"
    )
    expect(page.locator("body")).to_contain_text("Version 1 is already active")

    # Settings: save worker defaults, create/verify/restore a consistent backup.
    page.goto(f"{base_url}/settings", wait_until="load")
    expect(page.locator('[data-testid="settings-workspace"]')).to_contain_text(
        "ISOLATED SYNTHETIC DEMO"
    )
    expect(page.locator("body")).to_contain_text("not supported")
    settings_form = page.locator('form[action="/settings"]')
    settings_form.locator('select[name="default_adapter"]').select_option("fake")
    settings_form.locator('input[name="batch_size"]').fill("3")
    settings_form.locator('input[name="session_budget_minutes"]').fill("47")
    settings_form.locator('input[name="max_attempts"]').fill("4")
    settings_form.locator('input[name="reviewer_id"]').fill("Operator One")
    settings_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/settings?notice=settings_saved")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Console worker settings saved"
    )
    expect(page.locator('select[name="default_adapter"]')).to_have_value("fake")
    expect(page.locator('input[name="batch_size"]')).to_have_value("3")
    expect(page.locator('input[name="session_budget_minutes"]')).to_have_value("47")
    expect(page.locator('input[name="max_attempts"]')).to_have_value("4")

    backup_form = page.locator('form[action="/settings/backups"]')
    backup_form.locator('input[name="reviewer_id"]').fill("Operator One")
    backup_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/settings?notice=backup_created&backup_id=backup-*")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Consistent private state backup created"
    )
    expect(page.locator('[data-testid="settings-backups"]')).to_contain_text("backup-")
    verify_button = page.locator(
        'form[action^="/settings/backups/"][action$="/verify"] button'
    ).first
    verify_button.click()
    page.wait_for_url(f"{base_url}/settings?verify_backup=backup-*&notice=backup_verified")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Backup checksum verification ran"
    )
    expect(page.locator('[data-testid="backup-verification"]')).to_contain_text("valid")

    restore_form = page.locator('form[action="/settings/backups/restore"]')
    backup_options = restore_form.locator('select[name="backup_id"] option')
    assert backup_options.count() >= 1
    restore_form.locator('input[name="reviewer_id"]').fill("Operator One")
    expect(restore_form.locator("[data-confirm-submit]")).to_be_disabled()
    restore_form.locator("[data-confirm-checkbox]").check()
    restore_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{base_url}/settings?notice=backup_restored*")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Private state restored from the verified backup"
    )
    assert "pre_restore=backup-" in page.url
    expect(page.locator('[data-testid="settings-backups"] tbody tr')).to_have_count(2)


# ---------------------------------------------------------------------------
# Editorial, rights, and publication workflow


def test_console_ui_review_edit_approval_rights_revocation_and_publication(
    page, console_server, tmp_path
):
    base_url = console_server["base_url"]
    _login(page, base_url, REVIEWER_TOKEN)
    observation_id = DEMO_OBSERVATION_DUPLICATE
    review_url = f"{base_url}/review?observation_id={quote(observation_id, safe='')}"
    page.goto(review_url, wait_until="load")
    expect(page.locator('[data-testid="observation-detail"]')).to_be_visible()
    expect(page.locator('[data-testid="observation-text"]')).to_be_visible()

    # Edit requires a human reviewer identity and reason; revision is saved.
    edit_form = page.locator('form[action$="/edit"]')
    original_text = edit_form.locator('textarea[name="observation"]').input_value()
    edit_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    edit_form.locator('input[name="reason"]').fill("Synthetic Playwright edit")
    edit_form.locator('textarea[name="observation"]').fill(
        original_text + " (Playwright review edit)"
    )
    edit_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{review_url}&notice=observation_saved")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Observation revision saved"
    )
    expect(page.locator('[data-testid="observation-text"]')).to_contain_text(
        "(Playwright review edit)"
    )
    expect(page.locator('[data-testid="observation-detail"]')).to_contain_text("revision 3")

    # Revision comparison is explicit and displays the changed field.
    compare_form = page.locator('form[action="/review"]:has(select#compare-from)')
    compare_form.locator('select[name="compare_from"]').select_option("2")
    compare_form.locator('select[name="compare_to"]').select_option("3")
    compare_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{review_url}&compare_from=2&compare_to=3")
    expect(page.locator("body")).to_contain_text("Compare v2 → v3")
    expect(page.locator("body")).to_contain_text("observation")

    # Approval requires explicit dispositions for grounding and conflict, and
    # requires the confirmation checkbox before the submit control is enabled.
    decision_form = page.locator('form[action$="/decision"]')
    decision_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    decision_form.locator('select[name="decision"]').select_option("approved")
    decision_form.locator('select[name="grounding_disposition"]').select_option(
        "accepted_with_limitations"
    )
    decision_form.locator('select[name="conflict_disposition"]').select_option("qualified")
    decision_form.locator('textarea[name="notes"]').fill(
        "Synthetic human approval for Playwright verification."
    )
    expect(decision_form.locator("[data-confirm-submit]")).to_be_disabled()
    decision_form.locator("[data-confirm-checkbox]").check()
    expect(decision_form.locator("[data-confirm-submit]")).to_be_enabled()
    decision_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{review_url}&notice=decision_recorded")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Editorial decision recorded as a human decision"
    )
    expect(page.locator('[data-testid="observation-detail"]')).to_contain_text("approved")

    # Rights Management: record all four independent decisions, then revoke
    # publication and verify the revocation is visible in history.
    rights_url = f"{base_url}/rights?source_id=pri5-workshop"
    page.goto(rights_url, wait_until="load")
    expect(page.locator('[data-testid="rights-current"]')).to_be_visible()
    for dimension in ("acquisition", "processing", "quotation", "publication"):
        decide_form = page.locator('form[action="/rights/pri5-workshop/decide"]')
        decide_form.locator('select[name="dimension"]').select_option(dimension)
        decide_form.locator('select[name="status"]').select_option("granted")
        decide_form.locator('input[name="evidence_ref"]').fill(
            f"playwright-evidence-{dimension}"
        )
        decide_form.locator('input[name="decided_at"]').fill("2026-01-15")
        decide_form.locator('textarea[name="scope"]').fill(
            f"Synthetic Playwright {dimension} scope"
        )
        decide_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
        expect(decide_form.locator("[data-confirm-submit]")).to_be_disabled()
        decide_form.locator("[data-confirm-checkbox]").check()
        decide_form.locator("[data-confirm-submit]").click()
        page.wait_for_url(f"{rights_url}&notice=rights_recorded")
        expect(page.locator('[data-testid="notice"]')).to_contain_text(
            "Rights decision recorded"
        )
    expect(page.locator('[data-testid="rights-dimension-publication"]')).to_contain_text(
        "granted"
    )

    revoke_form = page.locator('form[action="/rights/pri5-workshop/revoke"]')
    revoke_form.locator('select[name="dimension"]').select_option("publication")
    revoke_form.locator('input[name="revocation_evidence_ref"]').fill(
        "playwright-revocation-evidence"
    )
    revoke_form.locator('input[name="revocation_decided_at"]').fill("2026-01-16")
    revoke_form.locator('textarea[name="revocation_reason"]').fill(
        "Synthetic Playwright revocation"
    )
    revoke_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    revoke_form.locator("[data-confirm-checkbox]").check()
    revoke_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{rights_url}&notice=rights_revoked")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Rights decision revoked; history is preserved"
    )
    expect(page.locator('[data-testid="rights-dimension-publication"]')).to_contain_text(
        "denied"
    )
    expect(page.locator('[data-testid="rights-history"]')).to_contain_text("revocation")

    # Publication is blocked while publication rights are denied.
    page.goto(
        f"{base_url}/publication?source_id=pri5-workshop&channel=community_beta",
        wait_until="load",
    )
    expect(page.locator('[data-testid="publication-eligibility"]')).to_be_visible()
    expect(page.locator('[data-testid="publication-eligibility"]')).to_contain_text(
        "blocked"
    )

    # Regrant publication rights so the approved observation becomes eligible.
    page.goto(rights_url, wait_until="load")
    decide_form = page.locator('form[action="/rights/pri5-workshop/decide"]')
    decide_form.locator('select[name="dimension"]').select_option("publication")
    decide_form.locator('select[name="status"]').select_option("granted")
    decide_form.locator('input[name="evidence_ref"]').fill("playwright-evidence-publication-2")
    decide_form.locator('input[name="decided_at"]').fill("2026-01-17")
    decide_form.locator('textarea[name="scope"]').fill("Synthetic Playwright publication regrant")
    decide_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    decide_form.locator("[data-confirm-checkbox]").check()
    decide_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{rights_url}&notice=rights_recorded")

    output_dir = console_server["config"].state_dir / "playwright-publication-output"
    page.goto(
        f"{base_url}/publication?source_id=pri5-workshop&channel=community_beta",
        wait_until="load",
    )
    expect(page.locator('[data-testid="publication-preview"]')).to_be_visible()
    generate_form = page.locator('form[action="/publication/pri5-workshop/generate"]')
    generate_form.locator('input[name="output_dir"]').fill(str(output_dir))
    generate_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    expect(generate_form.locator("[data-confirm-submit]")).to_be_disabled()
    generate_form.locator("[data-confirm-checkbox]").check()
    generate_form.locator("[data-confirm-submit]").click()
    page.wait_for_url(f"{base_url}/publication?source_id=pri5-workshop*notice=published")
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Publication generation completed"
    )
    expect(page.locator('[data-testid="publication-output"]')).to_contain_text("present")
    artifact = output_dir / "pri5-workshop.public.json"
    manifest = output_dir / "pri5-workshop.manifest.json"
    assert artifact.is_file() and manifest.is_file()
    generated_payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert generated_payload["source"]["source_id"] == "pri5-workshop"
    assert observation_id in {
        item.get("observation_id") for item in generated_payload.get("observations", [])
    }

    # Verify from the UI, tamper with the private output, and verify failure.
    verify_form = page.locator('form[action="/publication/pri5-workshop/verify"]')
    verify_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    verify_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/publication?source_id=pri5-workshop*notice=verified")
    expect(page.locator('[data-testid="publication-verification"]')).to_contain_text(
        "Verification: verified"
    )
    artifact.write_text(artifact.read_text(encoding="utf-8") + " ", encoding="utf-8")
    verify_form = page.locator('form[action="/publication/pri5-workshop/verify"]')
    verify_form.locator('input[name="output_dir"]').fill(str(output_dir))
    verify_form.locator('input[name="reviewer_id"]').fill("Reviewer One")
    verify_form.locator("button[type='submit']").click()
    page.wait_for_url(f"{base_url}/publication?source_id=pri5-workshop*notice=verified")
    expect(page.locator('[data-testid="publication-verification"]')).to_contain_text(
        "Verification: failed"
    )
    expect(page.locator('[data-testid="publication-verification"]')).to_contain_text(
        "Reason codes:"
    )
