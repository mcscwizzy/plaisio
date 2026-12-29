from __future__ import annotations

from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC

from tests.gui.pages.home import HomePage
from tests.gui.pages.reader import BibleReaderPage


PACK_VERSION = "lx6-67b3b000bef50a0c"


def _open_settings(driver, wait):
    driver.execute_script(
        "const root = document.scrollingElement || document.documentElement;"
        "if (root) root.scrollTop = 0; window.scrollTo(0, 0);"
        "window.dispatchEvent(new Event('scroll'));"
    )
    trigger = wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, '[data-testid="reader-controls-trigger"]'))
    )
    trigger.click()
    sheet = wait.until(EC.visibility_of_element_located((By.ID, "reader-controls-sheet")))
    manager = wait.until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "[data-lexicon-offline-manager]"))
    )
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", manager)
    wait.until(
        lambda current: current.execute_script(
            "return document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState"
        )
    )
    return sheet, manager


def test_selenium_offline_lexicon_manager_install_and_remove(driver, wait, base_url):
    driver.set_window_size(1440, 1000)
    HomePage(driver, wait, base_url).open().wait_loaded()

    sheet, manager = _open_settings(driver, wait)
    assert manager.get_attribute("data-lexicon-offline-installed") == "false"
    text = manager.text
    assert "8.42 MB" in text
    assert "never downloads the full lexical database automatically" in text
    assert "never uploaded or synchronized" in text

    manager.find_element(By.CSS_SELECTOR, '[data-testid="lexicon-offline-install"]').click()
    wait.until(
        lambda current: current.execute_script(
            "return document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState === 'installed'"
        )
    )
    assert manager.get_attribute("data-lexicon-offline-installed") == "true"
    assert manager.get_attribute("data-lexicon-offline-version") == PACK_VERSION
    assert "Installed" in manager.text

    sheet.find_element(By.CSS_SELECTOR, "[data-reader-controls-close]").click()
    wait.until(EC.invisibility_of_element_located((By.ID, "reader-controls-sheet")))

    reader = BibleReaderPage(driver, wait, base_url)
    reader.select_book("John").set_chapter(1)
    wait.until(
        EC.presence_of_element_located(
            (By.CSS_SELECTOR, '#chapter-reader [data-verse="1"] .verse-text')
        )
    )
    driver.find_element(By.CSS_SELECTOR, '#chapter-reader [data-verse="1"] .verse-text').click()
    wait.until(
        lambda current: current.execute_script(
            "return window.BHFStudySelection?.getState?.().startVerse === 1"
        )
    )
    wait.until(
        EC.element_to_be_clickable((By.CSS_SELECTOR, '[data-passage-action="word_study"]'))
    ).click()
    panel = wait.until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "#lexicon-panel"))
    )
    wait.until(
        EC.visibility_of_element_located(
            (By.CSS_SELECTOR, "#lexicon-panel [data-lexicon-study-output]")
        )
    )
    logos = wait.until(
        EC.element_to_be_clickable(
            (By.XPATH, "//*[@data-testid='word-study-token-choice'][contains(., 'λόγος')]")
        )
    )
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
    assert "G3056" in result.text
    assert "λόγος" in result.text
    depth = result.find_element(By.CSS_SELECTOR, ".word-study-depth")
    assert depth.get_attribute("data-depth-status") == "expanded"
    assert len(panel.find_elements(By.CSS_SELECTOR, ".word-study-result")) >= 1

    close_companion = driver.find_elements(
        By.CSS_SELECTOR, '[data-companion-state-control="closed"]'
    )
    if close_companion and close_companion[0].is_displayed():
        close_companion[0].click()

    sheet, manager = _open_settings(driver, wait)
    manager.find_element(By.CSS_SELECTOR, "[data-lexicon-offline-remove]").click()
    wait.until(
        lambda current: current.execute_script(
            "return document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineInstalled === 'false'"
        )
    )
    install = manager.find_element(By.CSS_SELECTOR, '[data-testid="lexicon-offline-install"]')
    assert install.is_displayed()
    assert install.text.strip() == "Download offline lexicon"
