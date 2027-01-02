from __future__ import annotations

import pytest

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="WebKit regression tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.webkit]


def test_webkit_word_study_and_expanded_lexicon_depth_stay_usable_on_mobile(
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
        console_errors: list[str] = []
        requests = []
        page.on("pageerror", lambda error: page_errors.append(error.stack or str(error)))
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("request", lambda request: requests.append(request))
        try:
            page.goto(f"{webkit_base_url}/", wait_until="load")
            page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
            page.locator(
                '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
            ).click()
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().startVerse === 1"
            )
            page.select_option('[data-testid="book-select"]', "John")
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().book === 'John'"
            )
            page.wait_for_selector('#chapter-reader [data-verse="1"] .verse-text')
            page.select_option('[data-testid="chapter-input"]', "1")
            page.wait_for_function(
                "() => String(window.BHFStudySelection?.getState?.().chapter) === '1'"
            )
            page.locator(
                '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
            ).click()
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().startVerse === 1 "
                "&& window.BHFStudySelection.getState().book === 'John'"
            )

            word_study = page.locator('[data-passage-action="word_study"]')
            word_study.wait_for(state="visible")
            word_study.click()

            panel = page.locator("#lexicon-panel")
            panel.locator("[data-lexicon-study-output]").wait_for(state="visible")
            choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
                has_text="λόγος"
            ).first
            choice.wait_for(state="visible")
            assert "G3056" in choice.inner_text()
            choice.click()

            result = panel.locator("[data-deterministic-study-result]")
            result.wait_for(state="visible")
            # The selected-word panel renders the verified lexical identity
            # immediately and hydrates the expanded scholarly detail lazily.
            result.locator(".word-study-depth").wait_for(state="visible")
            result_text = result.inner_text()
            assert "G3056" in result_text
            assert "λόγος" in result_text
            assert "noun" in result_text
            assert "Grammar in plain language" in result_text

            contextual = result.locator('[data-testid="word-study-contextual-sense"]')
            contextual.wait_for(state="visible")
            assert contextual.get_attribute("data-contextual-status") == "attested"
            contextual_text = contextual.inner_text()
            assert "John 1:1" in contextual_text
            assert "TBESG" in contextual_text
            assert "Sense III" in contextual_text
            assert "Divine Word or Logos" in contextual_text
            assert "does not mean the word has no meaning here" in contextual_text

            depth = result.locator(".word-study-depth")
            assert depth.get_attribute("data-depth-status") == "expanded"
            senses = depth.locator('[data-depth-section="expanded-senses"]')
            senses.locator(":scope > summary").click()
            assert "Expanded lexical senses and definitions" in senses.inner_text()
            assert "TBESG" in senses.inner_text()
            assert "Source identifier G3056" in senses.inner_text()
            assert "Of that by which the inward thought is expressed" in senses.inner_text()
            assert senses.locator("ol.word-study-depth-senses > li").count() == 16
            domains = depth.locator('[data-depth-section="semantic-domains"]')
            domains.locator(":scope > summary").click()
            assert "No license-cleared semantic-domain dataset is imported in LX5" in domains.inner_text()
            relations = depth.locator('[data-depth-section="relations"]')
            relations.locator(":scope > summary").click()
            assert "does not determine" in relations.inner_text()

            # Opening the lexical entry preserves the contextual reference.
            result.locator('[data-testid="word-study-open-entry"]').click()
            entry = panel.locator('[data-testid="lexicon-entry-detail"]')
            entry.wait_for(state="visible")
            entry_text = entry.inner_text()
            assert "G3056" in entry_text
            assert "λόγος" in entry_text
            assert "Contextual sense for John 1:1" in entry_text
            assert "Source citation for John 1:1" in entry_text
            entry_depth = entry.locator("[data-lexicon-expanded-depth]")
            assert entry_depth.get_attribute("data-depth-status") == "expanded"
            entry_senses = entry_depth.locator('[data-depth-section="expanded-senses"]')
            entry_senses.locator(":scope > summary").click()
            assert "Of that by which the inward thought is expressed" in entry_senses.inner_text()

            # Lexicon workspace search also shows Hebrew RTL and root guardrails.
            # Reopen Word Study from the reader to reach its workspace link.
            page.locator('[data-passage-action="word_study"]').click()
            panel.locator("[data-lexicon-study-output]").wait_for(state="visible")
            panel.locator('[data-testid="lexicon-show-search"]').first.click()
            page.locator('[data-testid="lexicon-search-input"]').wait_for(state="visible")
            page.locator('[data-testid="lexicon-language-filter"]').select_option("hebrew")
            page.locator('[data-testid="lexicon-search-input"]').fill("H2617")
            page.locator('[data-testid="lexicon-search-button"]').click()
            workspace = page.locator("[data-lexicon-workspace-root]")
            card = workspace.locator("[data-lexicon-result]").first
            card.wait_for(state="visible")
            assert "H2617" in card.inner_text()
            assert "Expanded senses" in card.inner_text()
            rtl = card.locator(".lexicon-lemma-text").first.evaluate(
                "el => ({direction: getComputedStyle(el).direction, dir: el.getAttribute('dir'), lang: el.getAttribute('lang')})"
            )
            assert rtl == {"direction": "rtl", "dir": "rtl", "lang": "he"}, rtl
            card.locator('[data-testid="lexicon-open-entry"]').click()
            hebrew_entry = workspace.locator('[data-testid="lexicon-entry-detail"]')
            hebrew_entry.wait_for(state="visible")
            hebrew_depth = hebrew_entry.locator("[data-lexicon-expanded-depth]")
            assert hebrew_depth.get_attribute("data-depth-status") == "expanded"
            hebrew_senses = hebrew_depth.locator('[data-depth-section="expanded-senses"]')
            hebrew_senses.locator(":scope > summary").click()
            assert "BDB I" in hebrew_senses.inner_text()
            assert "BDB II" in hebrew_senses.inner_text()
            root_relations = hebrew_depth.locator('[data-depth-section="relations"]')
            root_relations.locator(":scope > summary").click()
            root_relations.locator("h6", has_text="Root links").wait_for(state="visible")
            assert "does not determine" in root_relations.locator("[data-root-guardrail]").inner_text()
            assert "root links" in root_relations.inner_text().lower()

            # Lexical API requests never carry selected text or translation text.
            for request in requests:
                if "/api/lexicon/" in request.url:
                    assert request.method == "GET"
                    assert not (request.post_data or "")
                    assert "selected_text" not in request.url
                    assert "translation_text" not in request.url
                    assert "selected_word" not in request.url
                assert "selected_text=" not in request.url
                assert "translation_text=" not in request.url

            # Mobile-width layout remains usable without horizontal overflow.
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("() => window.innerWidth === 390")
            page.wait_for_function(
                """
                () => new Promise((resolve) => {
                  requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
                })
                """
            )
            metrics = page.evaluate(
                """
                () => ({
                  scrollWidth: document.documentElement.scrollWidth,
                  clientWidth: document.documentElement.clientWidth,
                })
                """
            )
            assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
            page.screenshot(path=str(tmp_path / "lexicon-lx5-webkit-mobile.png"))
            assert not page_errors, page_errors
            assert not console_errors, console_errors
        finally:
            context.close()
            browser.close()
