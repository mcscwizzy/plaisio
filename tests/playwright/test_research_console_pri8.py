"""Playwright Chromium coverage for PRI8 Research Console Git publication and
operational workflows.

Starts an isolated local console server with synthetic demo state, an isolated
Git repository, and fake git/gh executables. No real GitHub action runs.
"""

from __future__ import annotations

import os
from pathlib import Path
import threading
import time
from typing import Any, Iterator

import pytest
import requests as requests_lib
from uvicorn import Config, Server

from tools.research_console.app import create_app
from tests.playwright.support import capture_screenshot, free_port, set_viewport
from tests.test_podcast_research_pri8 import _prepare_git_workspace, make_git_env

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
def console_server_pri8(tmp_path: Path) -> Iterator[dict[str, Any]]:
    port = free_port()
    git_env = make_git_env(tmp_path)
    config, _service, output_dir, _observation_id = _prepare_git_workspace(tmp_path / "console", git_env)
    # The prepare helper uses the PRI7 test tokens; use the Playwright tokens and
    # free port for this isolated server instance.
    config.operator_token = OPERATOR_TOKEN
    config.reviewer_token = REVIEWER_TOKEN
    config.port = port
    config.host = "127.0.0.1"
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
            "git_env": git_env,
            "output_dir": output_dir,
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


def _capture(page, path: Path, width: int, height: int, *, anchor: str | None = None) -> None:
    set_viewport(page, width, height, mobile=width < 640)
    if anchor:
        page.locator(anchor).scroll_into_view_if_needed()
    else:
        page.evaluate("() => window.scrollTo(0, 0)")
    page.evaluate(
        "() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))"
    )
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (path.name, metrics)
    capture_screenshot(page, path)
    assert path.is_file() and path.stat().st_size > 0


def test_console_pri8_git_publication_and_operational_workflows(
    page, console_server_pri8, artifacts_dir: Path
):
    base_url = console_server_pri8["base_url"]
    capture_requested = os.environ.get("BHF_RESEARCH_CONSOLE_CAPTURE_SCREENSHOTS") == "1"
    screenshots_dir = (
        ROOT / "docs" / "screenshots" / "research-console"
        if capture_requested
        else artifacts_dir / "research-console"
    )
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    _login(page, base_url, OPERATOR_TOKEN)

    git_url = f"{base_url}/git?source_id=pri5-workshop&channel=community_beta"
    page.goto(git_url, wait_until="load")
    expect(page.locator("h1")).to_have_text("Git Publication")
    expect(page.locator('[data-testid="git-candidates"]')).to_be_visible()
    expect(page.locator('[data-testid="git-verified-preview"]')).to_be_visible()
    expect(page.locator('[data-testid="git-diff"]')).to_contain_text(
        "bhf_web/data/podcast-publication/pri5-workshop/pri5-workshop.public.json"
    )
    expect(page.locator('[data-testid="git-actions"]')).to_be_visible()
    branch_form = page.locator('form[action="/git/branch"]')
    expect(branch_form.locator("[data-confirm-submit]")).to_be_disabled()
    branch_form.locator("[data-confirm-checkbox]").check()
    expect(branch_form.locator("[data-confirm-submit]")).to_be_enabled()
    branch_form.locator("[data-confirm-checkbox]").uncheck()
    expect(page.locator(".primary-nav a[aria-current='page']")).to_have_text("Git Publication")

    _capture(page, screenshots_dir / "pri8-desktop-git.png", 1440, 900)
    _capture(
        page,
        screenshots_dir / "pri8-mobile-git.png",
        390,
        844,
        anchor='[data-testid="git-verified-preview"]',
    )
    set_viewport(page, 1440, 900)

    worker_url = f"{base_url}/worker?job_id=job-000003"
    page.goto(worker_url, wait_until="load")
    expect(page.locator("h1")).to_have_text("Worker Manager")
    expect(page.locator('[data-testid="worker-operational"]')).to_be_visible()
    expect(page.locator('[data-testid="worker-state-badge"]')).to_be_visible()
    expect(page.locator('[data-testid="worker-operational"]')).to_contain_text("execution verified: no")
    expect(page.locator('[data-testid="worker-recovery"]')).to_be_visible()
    expect(page.locator('[data-testid="worker-session-log"]')).to_be_visible()
    expect(page.locator('[data-testid="worker-smoke"]')).to_be_visible()
    expect(page.locator('[data-testid="worker-smoke"]')).to_contain_text("outstanding")

    _capture(
        page,
        screenshots_dir / "pri8-desktop-worker.png",
        1440,
        900,
        anchor='[data-testid="worker-operational"]',
    )
    _capture(
        page,
        screenshots_dir / "pri8-mobile-worker.png",
        390,
        844,
        anchor='[data-testid="worker-operational"]',
    )
    set_viewport(page, 1440, 900)

    # Exercise the operator-only browser workflow with fake git/gh executables.
    page.goto(git_url, wait_until="load")
    branch_form = page.locator('form[action="/git/branch"]')
    branch_form.locator('input[name="operator_id"]').fill("Operator One")
    branch_form.locator("[data-confirm-checkbox]").check()
    branch_form.locator("[data-confirm-submit]").click()
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Dedicated publication branch and worktree created"
    )

    commit_form = page.locator('form[action="/git/commit"]')
    commit_form.locator('input[name="operator_id"]').fill("Operator One")
    commit_form.locator("[data-confirm-checkbox]").check()
    commit_form.locator("[data-confirm-submit]").click()
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Publication commit created"
    )

    push_form = page.locator('form[action="/git/push"]')
    push_form.locator('input[name="operator_id"]').fill("Operator One")
    push_form.locator("[data-confirm-checkbox]").check()
    push_form.locator("[data-confirm-submit]").click()
    expect(page.locator('[data-testid="notice"]')).to_contain_text(
        "Publication feature branch pushed"
    )

    pr_form = page.locator('form[action="/git/pr"]')
    pr_form.locator('input[name="operator_id"]').fill("Operator One")
    pr_form.locator("[data-confirm-checkbox]").check()
    pr_form.locator("[data-confirm-submit]").click()
    expect(page.locator('[data-testid="git-pr-url"]')).to_contain_text(
        "https://github.com/example/plaisio/pull/143"
    )
    expect(page.locator('[data-testid="git-operations"]')).to_contain_text("git_pr_opened")
    expect(page.locator('[data-testid="git-operations"]')).to_contain_text("Operator One")

    # Reviewer sessions are read-only on Git Publication.
    page.goto(f"{base_url}/", wait_until="load")
    page.locator('form[action="/logout"] button').click()
    page.wait_for_url(f"{base_url}/login*")
    _login(page, base_url, REVIEWER_TOKEN)
    page.goto(git_url, wait_until="load")
    expect(page.locator(".primary-nav a[aria-current='page']")).to_have_text("Git Publication")
    expect(page.locator("body")).to_contain_text("Read-only session")
    assert page.locator('form[action="/git/branch"]').count() == 0
    assert page.locator('form[action="/git/commit"]').count() == 0
    assert page.locator('form[action="/git/push"]').count() == 0
    assert page.locator('form[action="/git/pr"]').count() == 0
