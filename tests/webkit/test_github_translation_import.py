from __future__ import annotations

import pytest


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="WebKit regression tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.webkit]

REVISION = "61622da8959f66266a977e50effd9534e9093384"
REPOSITORY_URL = "https://github.com/Beblia/Holy-Bible-XML-Format"
DISCLAIMER = (
    "PLAISIO supports XML imports but does not endorse, host, distribute, or provide "
    "support for third-party translation resources; users are responsible for obtaining "
    "translations lawfully."
)
SYNTHETIC_MARKER = "Synthetic WebKit test verse for offline reading."
RAW_PATTERN = "https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/**"


def _pinned_url(filename: str) -> str:
    return f"https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/{REVISION}/{filename}"


def _synthetic_bible_xml() -> str:
    parts = [
        '\ufeff<?xml version="1.0" encoding="UTF-8"?>',
        '<bible translation="English BSB (synthetic WebKit fixture)" status="Test fixture; Public Domain">',
        '<testament name="Old">',
    ]
    for book in range(1, 67):
        parts.append(f'<book number="{book}"><chapter number="1">')
        for verse in range(1, 471):
            text = SYNTHETIC_MARKER if (book == 43 and verse == 1) else "Synthetic test text."
            parts.append(f'<verse number="{verse}">{text}</verse>')
        parts.append("</chapter></book>")
    parts.append("</testament></bible>")
    return "".join(parts)


def test_webkit_github_translation_import_and_offline_reading(webkit_base_url):
    synthetic_xml = _synthetic_bible_xml()
    with playwright_sync.sync_playwright() as playwright:
        browser = playwright.webkit.launch()
        context = browser.new_context(service_workers="block")
        context.add_init_script("try { localStorage.setItem('bhf-data-protection-onboarded', 'test'); } catch (error) {}")
        page = context.new_page()
        page.set_default_timeout(45000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))

        def handle_download(route):
            if route.request.url == _pinned_url("EnglishBereanBible.xml"):
                route.fulfill(
                    status=200,
                    headers={
                        "Content-Type": "text/plain; charset=utf-8",
                        "Access-Control-Allow-Origin": "*",
                    },
                    body=synthetic_xml,
                )
                return
            route.abort("failed")

        context.route(RAW_PATTERN, handle_download)
        try:
            page.goto(f"{webkit_base_url}/", wait_until="load")
            page.wait_for_selector('#chapter-reader [data-verse="1"]')
            page.locator('[data-testid="translation-import-button"]').click()
            dialog = page.locator("[data-translation-import-dialog]")
            dialog.wait_for(state="visible")
            page.wait_for_function(
                "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
            )
            assert dialog.locator("[data-translation-import-tab='github']").get_attribute("aria-selected") == "true"
            assert dialog.locator("[data-github-import-section]").is_visible()
            assert not dialog.locator("[data-translation-import-manual]").is_visible()
            assert dialog.locator("[data-github-import-disclaimer]").text_content() == DISCLAIMER
            assert dialog.locator("[data-github-repository-link]").get_attribute("href") == REPOSITORY_URL
            assert dialog.locator("[data-github-import-confirm]").is_checked() is False
            assert dialog.locator("[data-github-import-consent]").is_hidden()
            bsb_button = dialog.locator(
                '[data-github-translation-id="bsb"] button[data-github-translation-import="bsb"]'
            )
            csb_entry = dialog.locator('[data-github-translation-id="csb"]')
            csb_button = csb_entry.locator('button[data-github-translation-import="csb"]')
            assert csb_button.is_visible()
            assert csb_button.text_content() == "Import"
            assert csb_button.is_enabled()
            assert csb_entry.locator("[data-github-translation-unverified]").count() == 0
            assert "Unverified" not in csb_entry.text_content()
            assert bsb_button.is_enabled()
            bsb_button.click()
            consent = dialog.locator("[data-github-import-consent]")
            consent.wait_for(state="visible")
            assert consent.locator("[data-github-import-disclaimer]").text_content() == DISCLAIMER
            consent.locator("[data-github-import-confirm]").check()
            consent.locator("[data-github-import-confirm-continue]").click()
            consent.wait_for(state="hidden")
            page.wait_for_function(
                "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
            )
            dialog.locator("[data-github-translation-id='bsb'] [data-github-translation-installed='bsb']").wait_for(
                state="visible"
            )
            stored = page.evaluate(
                """
                async () => {
                  const record = await window.BHFOfflineDB.get("translations", "bsb");
                  const payload = record?.payload || {};
                  const dataset = payload.dataset || {};
                  const offlineChapter = await window.BHFOfflineDB.readApiResponse(
                    "/api/bible/John/1?translation=bsb"
                  );
                  return {
                    installation: payload.installation || {},
                    translation: dataset.translation || {},
                    offlineVerse: offlineChapter?.verses?.[0]?.text || "",
                  };
                }
                """
            )
            assert stored["installation"]["device_local"] is True
            assert stored["installation"]["third_party"] is True
            assert stored["installation"]["source_url"] == _pinned_url("EnglishBereanBible.xml")
            assert stored["installation"]["source_revision"] == REVISION
            assert stored["translation"]["source_revision"] == REVISION
            assert stored["translation"]["third_party"] is True
            assert stored["offlineVerse"] == SYNTHETIC_MARKER
            page.wait_for_function(
                "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
                arg=SYNTHETIC_MARKER,
            )
            assert page.locator("[data-reader-translation]").input_value() == "bsb"
            page.keyboard.press("Escape")
            dialog.wait_for(state="hidden")
            assert page_errors == []
        finally:
            context.close()
            browser.close()
