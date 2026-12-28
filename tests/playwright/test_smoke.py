from __future__ import annotations

import pytest
import requests

from tests.playwright.support import open_home


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright, pytest.mark.smoke]


def test_browser_smoke_home_reader_shell_loads(page, public_app_base_url):
    open_home(page, public_app_base_url)
    expect(page.locator('[data-testid="app-title"]')).to_have_text("PLAISIO")
    expect(page.locator('[data-testid="book-select"]')).to_be_visible()
    expect(page.locator("#chapter-reader [data-verse]").first).to_be_visible()


def test_browser_smoke_health_endpoint(public_app_base_url):
    response = requests.get(f"{public_app_base_url}/api/health", timeout=5)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
