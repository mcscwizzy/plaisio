from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select

from tests.gui.pages.home import HomePage
from tests.gui.pages.reader import BibleReaderPage


def test_selenium_lexicon_depth_contextual_sense_plain_grammar_and_rtl(
    driver, wait, base_url
):
    driver.set_window_size(1440, 1000)
    HomePage(driver, wait, base_url).open().wait_loaded()
    reader = BibleReaderPage(driver, wait, base_url)
    reader.select_book("John").set_chapter(1)
    wait.until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, '#chapter-reader [data-verse="1"] .verse-text')
        )
    )
    verse = driver.find_element(By.CSS_SELECTOR, '#chapter-reader [data-verse="1"] .verse-text')
    verse.click()
    wait.until(
        lambda current: current.execute_script(
            "return window.BHFStudySelection?.getState?.().startVerse === 1"
        )
    )

    word_study = wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, '[data-passage-action="word_study"]'))
    )
    word_study.click()
    wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, "#lexicon-panel [data-lexicon-study-output]")
        )
    )
    logos = wait.until(
        EC.element_to_be_clickable(
            (
                By.XPATH,
                "//*[@data-testid='word-study-token-choice'][contains(., 'λόγος')]",
            )
        )
    )
    assert "G3056" in logos.text
    logos.click()

    result = wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, "#lexicon-panel [data-deterministic-study-result]")
        )
    )
    wait.until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, "#lexicon-panel [data-word-study-selected-detail] .word-study-depth")
        )
    )
    text = result.text
    text_lower = text.lower()
    assert "G3056" in text
    assert "λόγος" in text
    assert "grammar in plain language" in text_lower
    assert "noun" in text_lower
    assert "contextual sense for john 1:1" in text_lower
    assert "source-attested contextual sense" in text_lower
    assert "tbesg" in text_lower
    assert "sense iii" in text_lower
    assert "divine word or logos" in text_lower
    assert "source citation for john 1:1" in text_lower
    assert "explicitly cites this verse for a numbered sense" in text_lower

    grammar_advanced = result.find_element(
        By.CSS_SELECTOR, "details.word-study-grammar-advanced > summary"
    )
    grammar_advanced.click()
    wait.until(
        lambda current: "Original morphology code"
        in current.find_element(By.CSS_SELECTOR, "#lexicon-panel [data-deterministic-study-result]").text
    )
    result_text = result.text
    result_lower = result_text.lower()
    assert "n-nsm" in result_lower
    assert "source expansion" in result_lower
    assert "stepbible" in result_lower
    assert "cc by 4.0" in result_lower

    senses_summary = result.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="expanded-senses"] > summary'
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", senses_summary)
    senses_summary.click()
    senses = wait.until(
        EC.visibility_of_element_located(
            (
                By.CSS_SELECTOR,
                '#lexicon-panel .word-study-depth details[data-depth-section="expanded-senses"]',
            )
        )
    )
    senses_text = senses.text.lower()
    assert "expanded lexical senses and definitions" in senses_text
    assert "16 senses" in senses_text
    assert "tbesg" in senses_text
    assert "source identifier g3056" in senses_text
    assert "of that by which the inward thought is expressed" in senses_text
    assert len(senses.find_elements(By.CSS_SELECTOR, "ol.word-study-depth-senses > li")) == 16

    domains_summary = result.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="semantic-domains"] > summary'
    )
    domains_summary.click()
    wait.until(
        lambda current: "No license-cleared semantic-domain dataset is imported in LX5"
        in current.find_element(
            By.CSS_SELECTOR,
            '#lexicon-panel .word-study-depth details[data-depth-section="semantic-domains"]',
        ).text
    )

    open_entry = wait.until(
        EC.element_to_be_clickable(
            (By.CSS_SELECTOR, '#lexicon-panel [data-testid="word-study-open-entry"]')
        )
    )
    open_entry.click()
    entry = wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, '#lexicon-panel [data-testid="lexicon-entry-detail"]')
        )
    )
    entry_text = entry.text
    entry_lower = entry_text.lower()
    assert "g3056" in entry_lower
    assert "λόγος" in entry_text
    assert "contextual sense for john 1:1" in entry_lower
    assert "sense iii" in entry_lower
    assert "source citation for john 1:1" in entry_lower
    entry_senses_summary = entry.find_element(
        By.CSS_SELECTOR,
        'details[data-depth-section="expanded-senses"] > summary',
    )
    driver.execute_script(
        "arguments[0].scrollIntoView({block: 'center'});", entry_senses_summary
    )
    entry_senses_summary.click()
    entry_senses = entry.find_element(
        By.CSS_SELECTOR,
        'details[data-depth-section="expanded-senses"]',
    )
    wait.until(
        lambda current: "of that by which the inward thought is expressed" in entry_senses.text.lower()
    )
    entry_senses_lower = entry_senses.text.lower()
    assert "tbesg" in entry_senses_lower
    assert "source identifier: g3056" in entry_senses_lower

    # Open the Lexicon workspace search and verify Hebrew RTL and roots.
    # Reopen Word Study from the reader to reach its workspace link.
    wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, '[data-passage-action="word_study"]'))
    ).click()
    wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, "#lexicon-panel [data-lexicon-study-output]")
        )
    )
    search_button = wait.until(
        EC.element_to_be_clickable(
            (By.CSS_SELECTOR, '#lexicon-panel [data-testid="lexicon-show-search"]')
        )
    )
    search_button.click()
    search_input = wait.until(
        EC.visibility_of_element_located((By.CSS_SELECTOR, '[data-testid="lexicon-search-input"]'))
    )
    Select(
        driver.find_element(By.CSS_SELECTOR, '[data-testid="lexicon-language-filter"]')
    ).select_by_value("hebrew")
    search_input.clear()
    search_input.send_keys("H2617")
    driver.find_element(By.CSS_SELECTOR, '[data-testid="lexicon-search-button"]').click()
    workspace = driver.find_element(By.CSS_SELECTOR, "[data-lexicon-workspace-root]")
    wait.until(
        lambda current: "H2617" in current.find_element(By.CSS_SELECTOR, "[data-lexicon-result]").text
    )
    card = workspace.find_element(By.CSS_SELECTOR, "[data-lexicon-result]")
    assert "expanded senses" in card.text.lower()
    lemma = card.find_element(By.CSS_SELECTOR, ".lexicon-lemma-text")
    rtl = driver.execute_script(
        "return {direction: getComputedStyle(arguments[0]).direction, dir: arguments[0].getAttribute('dir'), lang: arguments[0].getAttribute('lang')};",
        lemma,
    )
    assert rtl == {"direction": "rtl", "dir": "rtl", "lang": "he"}, rtl
    card.find_element(By.CSS_SELECTOR, '[data-testid="lexicon-open-entry"]').click()
    hebrew_entry = wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, '[data-lexicon-workspace-root] [data-testid="lexicon-entry-detail"]')
        )
    )
    hebrew_summary = hebrew_entry.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="expanded-senses"] > summary'
    )
    driver.execute_script(
        "arguments[0].scrollIntoView({block: 'center'});", hebrew_summary
    )
    hebrew_summary.click()
    hebrew_senses = hebrew_entry.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="expanded-senses"]'
    )
    wait.until(lambda current: "bdb ii" in hebrew_senses.text.lower())
    hebrew_senses_text = hebrew_senses.text.lower()
    assert "bdb i" in hebrew_senses_text
    assert "kindness" in hebrew_senses_text
    assert "shame" in hebrew_senses_text
    relations_summary = hebrew_entry.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="relations"] > summary'
    )
    driver.execute_script(
        "arguments[0].scrollIntoView({block: 'center'});", relations_summary
    )
    relations_summary.click()
    relations = hebrew_entry.find_element(
        By.CSS_SELECTOR, 'details[data-depth-section="relations"]'
    )
    wait.until(lambda current: "root links" in relations.text.lower())
    assert "does not determine" in relations.find_element(
        By.CSS_SELECTOR, "[data-root-guardrail]"
    ).text.lower()

    # Browser requests never carry selected text or translation text.
    resource_urls = driver.execute_script(
        "return performance.getEntriesByType('resource').map(entry => entry.name);"
    )
    for url in resource_urls:
        assert "selected_text=" not in url
        assert "selected_word=" not in url
        assert "translation_text=" not in url
        assert "<XMLBIBLE" not in url
