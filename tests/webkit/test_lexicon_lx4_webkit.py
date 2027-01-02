from __future__ import annotations

import pytest

playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="WebKit regression tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.webkit]


def _select_text(page, phrase: str, verse: int = 1) -> None:
    page.evaluate(
        """
        ({phrase, verse}) => {
          const root = document.querySelector(
            `#chapter-reader .reader-pane.is-active [data-verse="${verse}"] .verse-text`
          ) || document.querySelector(`#chapter-reader [data-verse="${verse}"] .verse-text`);
          if (!root) throw new Error('verse text not found');
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          const nodes = [];
          let full = '';
          while (walker.nextNode()) {
            nodes.push({node: walker.currentNode, start: full.length});
            full += walker.currentNode.textContent || '';
          }
          const start = full.indexOf(phrase);
          if (start < 0) throw new Error(`phrase not found: ${phrase}`);
          const end = start + phrase.length;
          const locate = (offset) => {
            for (const entry of nodes) {
              const length = (entry.node.textContent || '').length;
              if (offset <= entry.start + length) {
                return {node: entry.node, offset: Math.max(0, offset - entry.start)};
              }
            }
            const last = nodes[nodes.length - 1];
            return {node: last.node, offset: (last.node.textContent || '').length};
          };
          const from = locate(start);
          const to = locate(end);
          const range = document.createRange();
          range.setStart(from.node, from.offset);
          range.setEnd(to.node, to.offset);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          document.dispatchEvent(new Event('selectionchange'));
        }
        """,
        {"phrase": phrase, "verse": verse},
    )
    page.wait_for_function(
        "phrase => window.BHFStudySelection?.getState?.().textSelection === true "
        "&& window.BHFStudySelection.getState().selectedText.includes(phrase)",
        arg=phrase,
    )


def test_webkit_reader_alignment_confirmation_mobile_and_reference_only_requests(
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
            page.select_option('[data-testid="book-select"]', "Genesis")
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().book === 'Genesis'"
            )
            page.wait_for_selector('#chapter-reader [data-verse="1"] .verse-text')
            _select_text(page, "In the beginning")
            word_study = page.locator('[data-passage-action="word_study"]')
            word_study.wait_for(state="visible")
            word_study.click()

            panel = page.locator("#lexicon-panel")
            result = panel.locator("[data-alignment-result]")
            result.wait_for(state="visible")
            assert "H7225" in result.inner_text()
            assert "Multiword rendering" in result.inner_text()
            candidate = result.locator('[data-alignment-candidate][data-alignment-rank="1"]')
            candidate.locator('[data-testid="alignment-confirm"]').click()
            confirmed = panel.locator('[data-testid="alignment-confirmed"]')
            confirmed.wait_for(state="visible")
            assert "User-confirmed association" in confirmed.inner_text()
            confirmed.locator('[data-testid="alignment-open-entry"]').first.click()
            entry = panel.locator('[data-testid="lexicon-entry-detail"]')
            entry.wait_for(state="visible")
            assert "H7225" in entry.inner_text()

            # The lexeme request contains only reference parameters.
            token_requests = [
                request for request in requests if "/api/lexicon/verse-tokens" in request.url
            ]
            assert token_requests
            for request in token_requests:
                assert request.method == "GET"
                assert not (request.post_data or "")
                assert "selected_text" not in request.url
                assert "translation_text" not in request.url
                assert "selected_word" not in request.url

            # Mobile-width layout remains usable without horizontal overflow.
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_function("() => window.innerWidth === 390")
            page.wait_for_function(
                """
                () => {
                  requestAnimationFrame(() => {});
                  return true;
                }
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
            page.screenshot(path=str(tmp_path / "lexicon-lx4-webkit-mobile.png"))
            assert not page_errors, page_errors
            assert not console_errors, console_errors
        finally:
            context.close()
            browser.close()
