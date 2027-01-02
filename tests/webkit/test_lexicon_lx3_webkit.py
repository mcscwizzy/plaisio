from __future__ import annotations

import pytest

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="WebKit regression tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.webkit]


def test_webkit_visible_word_study_lexicon_search_entry_and_rtl_concordance(webkit_base_url):
    with playwright_sync.sync_playwright() as playwright:
        browser = playwright.webkit.launch()
        context = browser.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=1)
        context.add_init_script("try { localStorage.setItem('bhf-data-protection-onboarded', 'test'); } catch (error) {}")
        page = context.new_page()
        page.set_default_timeout(45000)
        page_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        try:
            page.goto(f"{webkit_base_url}/", wait_until="load")
            page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
            page.locator(
                '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
            ).click()
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().startVerse === 1"
            )
            word_study_button = page.locator('[data-passage-action="word_study"]')
            word_study_button.wait_for(state="visible")
            word_study_button.click()

            panel = page.locator("#lexicon-panel")
            panel.locator(".word-study-reader").wait_for(state="visible")
            choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
                has_text="λόγος"
            ).first
            choice.wait_for(state="visible")
            choice.click()
            result = panel.locator("[data-deterministic-study-result]")
            result.wait_for(state="visible")
            assert "G3056" in result.inner_text()
            assert "λόγος" in result.inner_text()

            # Open the Lexicon workspace from the visible Word Study control.
            panel.locator('[data-testid="lexicon-show-search"]').click()
            workspace = page.locator("[data-lexicon-workspace-root]")
            workspace.wait_for(state="visible")
            page.locator('[data-testid="lexicon-search-input"]').fill("H2617")
            page.locator('[data-testid="lexicon-search-button"]').click()
            card = workspace.locator('[data-lexicon-result]').first
            card.wait_for(state="visible")
            card_text = card.inner_text()
            assert "H2617" in card_text
            assert "חֶסֶד" in card_text
            rtl = card.locator(".lexicon-lemma-text").first.evaluate(
                "el => ({direction: getComputedStyle(el).direction, dir: el.getAttribute('dir'), lang: el.getAttribute('lang')})"
            )
            assert rtl == {"direction": "rtl", "dir": "rtl", "lang": "he"}, rtl

            card.locator('[data-testid="lexicon-open-entry"]').click()
            entry = workspace.locator('[data-testid="lexicon-entry-detail"]')
            entry.wait_for(state="visible")
            assert "H2617" in entry.inner_text()
            entry.locator('[data-testid="lexicon-entry-concordance-button"]').click()
            concordance = workspace.locator("[data-lexicon-concordance-region]")
            concordance.wait_for(state="visible")
            concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("Psalms")
            occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
                has_text="Psalms 23:6 · word 3"
            ).first
            occurrence.wait_for(state="visible")
            assert "H2617" in occurrence.inner_text()

            # Mobile-width layout remains usable without horizontal overflow.
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("() => window.innerWidth === 390")
            metrics = page.evaluate(
                """
                () => {
                  requestAnimationFrame(() => {});
                  return {
                    scrollWidth: document.documentElement.scrollWidth,
                    clientWidth: document.documentElement.clientWidth,
                  };
                }
                """
            )
            assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
            assert not page_errors, page_errors
            assert not console_errors, console_errors
        finally:
            context.close()
            browser.close()
