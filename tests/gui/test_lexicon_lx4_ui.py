from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC

from tests.gui.pages.home import HomePage
from tests.gui.pages.reader import BibleReaderPage


def _select_phrase(driver, wait, phrase: str, verse: int = 1) -> None:
    script = """
        {
          const {phrase, verse} = arguments[0];
          const root = document.querySelector(
            `#chapter-reader .reader-pane.is-active [data-verse="${verse}"] .verse-text`
          ) || document.querySelector(`#chapter-reader [data-verse="${verse}"] .verse-text`);
          if (!root) return false;
          const text = root.textContent || '';
          const start = text.indexOf(phrase);
          if (start < 0) return false;
          const end = start + phrase.length;
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          const nodes = [];
          let full = '';
          while (walker.nextNode()) {
            nodes.push({node: walker.currentNode, start: full.length});
            full += walker.currentNode.textContent || '';
          }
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
          return true;
        }
    """
    assert driver.execute_script(script, {"phrase": phrase, "verse": verse})
    wait.until(
        lambda current: current.execute_script(
            "return Boolean(window.BHFStudySelection?.getState?.().textSelection)"
        )
    )
    wait.until(
        lambda current: phrase
        in (current.execute_script("return window.BHFStudySelection.getState().selectedText || ''") or "")
    )


def test_selenium_alignment_selection_confirmation_and_lexical_entry(driver, wait, base_url):
    driver.set_window_size(1440, 1000)
    HomePage(driver, wait, base_url).open().wait_loaded()
    reader = BibleReaderPage(driver, wait, base_url)
    reader.select_book("Genesis").set_chapter(1)
    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, '#chapter-reader [data-verse="1"] .verse-text')))
    _select_phrase(driver, wait, "In the beginning", verse=1)

    word_study = wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, '[data-passage-action="word_study"]'))
    )
    word_study.click()
    result = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, "#lexicon-panel [data-alignment-result]"))
    )
    panel_text = result.text
    assert "H7225" in panel_text
    assert "In the beginning" in panel_text
    assert "Multiword rendering" in panel_text
    assert "not verified scholarly alignments" in panel_text
    assert not driver.find_elements(By.CSS_SELECTOR, '[data-testid="alignment-confirmed"]')

    confirm = wait.until(
        EC.element_to_be_clickable(
            (By.CSS_SELECTOR, '#lexicon-panel [data-alignment-candidate][data-alignment-rank="1"] [data-testid="alignment-confirm"]')
        )
    )
    confirm.click()
    confirmed = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, '#lexicon-panel [data-testid="alignment-confirmed"]'))
    )
    assert "User-confirmed association" in confirmed.text
    assert "H7225" in confirmed.text

    confirmed.find_element(By.CSS_SELECTOR, '[data-testid="alignment-open-entry"]').click()
    entry = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, '#lexicon-panel [data-testid="lexicon-entry-detail"]'))
    )
    assert "H7225" in entry.text
    assert "Open Scriptures Hebrew Lexicon" in entry.text

    # Client-side alignment requests stay reference-only.
    resource_urls = driver.execute_script(
        "return performance.getEntriesByType('resource').map(entry => entry.name);"
    )
    token_urls = [url for url in resource_urls if "/api/lexicon/verse-tokens" in url]
    assert token_urls
    for url in token_urls:
        assert "selected_text=" not in url
        assert "selected_word=" not in url
        assert "translation_text=" not in url
        assert "book=Genesis" in url and "chapter=1" in url and "verse=1" in url
