from __future__ import annotations

import pytest

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="WebKit regression tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.webkit]

SENTINEL = "WEBKIT_LX6_PERSONAL_SENTINEL"
PACK_VERSION = "lx6-67b3b000bef50a0c"


def _select_john_1_1(page) -> None:
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    page.select_option('[data-testid="book-select"]', "John")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().book === 'John'"
    )
    page.select_option('[data-testid="chapter-input"]', "1")
    page.wait_for_function(
        "() => String(window.BHFStudySelection?.getState?.().chapter) === '1'"
    )
    page.wait_for_selector('#chapter-reader [data-verse="1"] .verse-text')
    page.locator(
        '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
    ).click()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 1"
    )


def _open_settings(page):
    page.evaluate(
        "() => { (document.scrollingElement || document.documentElement).scrollTop = 0; window.scrollTo(0, 0); window.dispatchEvent(new Event('scroll')); }"
    )
    page.wait_for_timeout(150)
    page.locator('[data-testid="reader-controls-trigger"]').click()
    sheet = page.locator("#reader-controls-sheet")
    sheet.wait_for(state="visible")
    manager = sheet.locator("[data-lexicon-offline-manager]")
    manager.scroll_into_view_if_needed()
    page.wait_for_function(
        "() => document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState"
    )
    return sheet, manager


def test_webkit_optional_offline_lexicon_install_word_study_offline_and_remove(
    webkit_base_url, tmp_path
):
    with playwright_sync.sync_playwright() as playwright:
        browser = playwright.webkit.launch()
        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
            device_scale_factor=1,
        )
        context.add_init_script("try { localStorage.setItem('bhf-data-protection-onboarded', 'test'); } catch (error) {}")
        page = context.new_page()
        page.set_default_timeout(45000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
        try:
            page.goto(f"{webkit_base_url}/", wait_until="load")
            page.wait_for_selector('html[data-reader-ready="true"]', state="attached")

            # Personal study data that removal must not delete.
            page.evaluate(
                """sentinel => (async () => {
                  const db = window.BHFOfflineDB;
                  await db.put("notes", {id: "wk-note", book: "John", chapter: 1, verse: 1, text: sentinel, updated_at: "2026-12-27T00:00:00Z"});
                  await db.put("highlights", {id: "wk-highlight", book: "John", chapter: 1, verse: 1, text: sentinel, created_at: "2026-12-27T00:00:00Z"});
                  await db.put("savedStudies", {id: "wk-study", title: sentinel, reference: "John 1:1", created_at: "2026-12-27T00:00:00Z"});
                  await db.put("translations", {id: "wk-translation", payload: {id: "wk-translation", label: sentinel, installation: {device_local: true}, verses: {"John 1:1": sentinel}}});
                })()""",
                SENTINEL,
            )

            _, manager = _open_settings(page)
            assert manager.get_attribute("data-lexicon-offline-installed") == "false"
            manager_text = manager.inner_text()
            assert "8.42 MB" in manager_text
            assert "never downloads the full lexical database automatically" in manager_text
            assert "never uploaded or synchronized" in manager_text
            manager.locator('[data-testid="lexicon-offline-install"]').click()
            page.wait_for_function(
                "() => document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState === 'installed'",
                timeout=60000,
            )
            assert manager.get_attribute("data-lexicon-offline-installed") == "true"
            assert manager.get_attribute("data-lexicon-offline-version") == PACK_VERSION
            assert "Installed" in manager.inner_text()
            page.locator("[data-reader-controls-close]").click()
            sheet = page.locator("#reader-controls-sheet")
            sheet.wait_for(state="hidden")

            _select_john_1_1(page)
            page.locator('[data-passage-action="word_study"]').click()
            panel = page.locator("#lexicon-panel")
            panel.locator("[data-lexicon-study-output]").wait_for(state="visible")
            choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
                has_text="λόγος"
            ).first
            choice.wait_for(state="visible")
            choice.click()
            result = panel.locator("[data-deterministic-study-result]")
            result.wait_for(state="visible")
            assert "G3056" in result.inner_text()
            assert result.locator(".word-study-depth").get_attribute("data-depth-status") == "expanded"

            # Offline Word Study uses the installed pack without any network request.
            context.set_offline(True)
            assert page.evaluate("() => navigator.onLine") is False
            offline_requests: list[str] = []
            page.on("request", lambda request: offline_requests.append(request.url))
            page.locator('[data-passage-action="word_study"]').click()
            result.wait_for(state="visible")
            result_text = result.inner_text()
            assert "G3056" in result_text
            assert "λόγος" in result_text
            assert "Grammar in plain language" in result_text
            assert result.locator(".word-study-depth").get_attribute("data-depth-status") == "expanded"
            page.wait_for_timeout(300)
            assert offline_requests == [], offline_requests
            page.screenshot(path=str(tmp_path / "webkit-lx6-offline-word-study.png"))
            context.set_offline(False)

            # Remove via settings and verify personal data remains intact.
            close = page.locator('[data-companion-state-control="closed"]')
            if close.is_visible():
                close.click()
                page.wait_for_timeout(100)
            _, manager = _open_settings(page)
            manager.locator("[data-lexicon-offline-remove]").click()
            page.wait_for_function(
                "() => document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineInstalled === 'false'",
                timeout=30000,
            )
            assert manager.locator('[data-testid="lexicon-offline-install"]').is_visible()
            personal = page.evaluate(
                """sentinel => (async () => {
                  const db = window.BHFOfflineDB;
                  const note = await db.get("notes", "wk-note");
                  const highlight = await db.get("highlights", "wk-highlight");
                  const study = await db.get("savedStudies", "wk-study");
                  const translation = await db.get("translations", "wk-translation");
                  return Boolean(note && String(note.text || "").includes(sentinel))
                    && Boolean(highlight && String(highlight.text || "").includes(sentinel))
                    && Boolean(study && String(study.title || "").includes(sentinel))
                    && Boolean(translation && JSON.stringify(translation.payload || {}).includes(sentinel));
                })()""",
                SENTINEL,
            )
            assert personal is True
            assert page_errors == [], page_errors
        finally:
            context.close()
            browser.close()
