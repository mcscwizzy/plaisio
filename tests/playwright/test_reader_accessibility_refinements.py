from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.playwright.support import (
    capture_screenshot,
    open_home,
    select_passage,
    set_theme,
    set_viewport,
    wait_for_panel_animations_idle,
)


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]

SCREENSHOT_DIR = os.environ.get("BHF_READER_ACCESSIBILITY_SCREENSHOT_DIR", "").strip()
EXPECTED_FONT_VALUES = [
    "classic-serif",
    "traditional-serif",
    "modern-sans",
    "system",
    "literata",
    "source-serif-4",
    "lexend",
    "atkinson-hyperlegible",
    "opendyslexic",
]
EXPECTED_FONT_LABELS = [
    "Classic Serif",
    "Traditional Serif",
    "Modern Sans Serif",
    "System",
    "Literata",
    "Source Serif 4",
    "Lexend",
    "Atkinson Hyperlegible",
    "OpenDyslexic",
]


def _capture(page, name: str) -> None:
    if not SCREENSHOT_DIR:
        return
    capture_screenshot(page, Path(SCREENSHOT_DIR) / name)


def _set_font_size_via_keyboard(page, slider, value: int) -> None:
    slider.focus()
    page.keyboard.press("Home")
    for _ in range(value - 15):
        page.keyboard.press("ArrowRight")
    expect(slider).to_have_value(str(value))


def _wait_reader_ready(page) -> None:
    page.locator('[data-testid="reader-passage"]').wait_for(state="attached")
    page.locator("#chapter-reader [data-verse]").first.wait_for(state="attached")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")


def _wait_translations_loaded(page) -> None:
    page.wait_for_function(
        "() => document.querySelectorAll('[data-testid=\"translation-select\"] option').length > 1"
    )


def _open_appearance(page) -> None:
    toggle = page.locator('[data-testid="reader-appearance-toggle"]')
    controls = page.locator('[data-testid="reader-controls-trigger"]')
    if toggle.is_visible():
        toggle.click()
    else:
        controls.click()
        sheet = page.locator('[data-reader-controls-sheet]')
        expect(sheet).to_have_attribute("open", "")
        page.locator('[data-testid="mobile-reader-appearance"]').click()
    dialog = page.locator('[data-reader-appearance-dialog]')
    expect(dialog).to_be_visible()
    page.wait_for_function(
        "() => document.querySelector('[data-reader-appearance-dialog]')?.open === true"
    )


def _set_preferences(page, *, font: str, font_size: int, line_height: float = 1.8) -> None:
    page.evaluate(
        """(prefs) => {
          localStorage.setItem('bhf-reader-appearance', JSON.stringify(prefs));
        }""",
        {"font": font, "fontSize": font_size, "lineHeight": line_height},
    )
    page.reload(wait_until="load")
    _wait_reader_ready(page)


def _scroll_verse_to_center(page, verse: int) -> None:
    page.evaluate(
        """(verseNumber) => {
          const pane = document.querySelector('#chapter-reader .reader-pane.is-active')
            || document.querySelector('#chapter-reader');
          const verse = pane?.querySelector(`[data-verse="${verseNumber}"]`);
          verse?.scrollIntoView({block: 'center'});
        }""",
        verse,
    )
    page.evaluate(
        "() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )


def _selection_state(page):
    return page.evaluate("() => window.BHFStudySelection?.getState?.() || null")


def _size_and_overflow_metrics(page):
    return page.evaluate(
        """() => {
          const root = document.documentElement;
          const pane = document.querySelector('#chapter-reader .reader-pane.is-active')
            || document.querySelector('#chapter-reader');
          const text = pane?.querySelector('.chapter-text');
          const textRect = text?.getBoundingClientRect();
          const verses = Array.from(pane?.querySelectorAll('[data-verse]') || []);
          const clipped = verses
            .map((verse) => {
              const rect = verse.getBoundingClientRect();
              return {
                verse: verse.dataset.verse,
                left: rect.left,
                right: rect.right,
                width: rect.width,
              };
            })
            .filter((item) => item.width > 0 && (item.left < -1 || item.right > window.innerWidth + 1));
          const outsideHorizontal = clipped.slice(0, 8);
          return {
            innerWidth: window.innerWidth,
            clientWidth: root.clientWidth,
            scrollWidth: root.scrollWidth,
            bodyScrollWidth: document.body.scrollWidth,
            chapterTextClientWidth: text?.clientWidth || 0,
            chapterTextScrollWidth: text?.scrollWidth || 0,
            textLeft: textRect?.left ?? 0,
            textRight: textRect?.right ?? 0,
            fontSize: text ? getComputedStyle(text).fontSize : '',
            fontFamily: text ? getComputedStyle(text).fontFamily : '',
            verseCount: verses.length,
            outsideHorizontal,
          };
        }"""
    )


def _dialog_touch_targets(page):
    return page.evaluate(
        """() => {
          const dialog = document.querySelector('[data-reader-appearance-dialog]');
          if (!dialog) return [];
          return Array.from(
            dialog.querySelectorAll('button, select, input[type="range"]')
          )
            .filter((element) => element.getClientRects().length)
            .map((element) => {
              const rect = element.getBoundingClientRect();
              return {
                tag: element.tagName.toLowerCase(),
                testid: element.dataset.testid || '',
                label: element.getAttribute('aria-label') || element.textContent.trim().slice(0, 40),
                width: rect.width,
                height: rect.height,
              };
            });
        }"""
    )


def test_desktop_companion_minimize_preserves_context_and_restores(
    page, public_app_base_url
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, public_app_base_url)
    set_theme(page, "light")
    _wait_translations_loaded(page)

    panel = page.locator("[data-study-companion]")
    expect(panel).to_have_attribute("data-companion-state", "study")
    wait_for_panel_animations_idle(page)

    page.locator('[data-testid="translation-select"]').select_option("asv")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().translation === 'asv'"
    )
    page.locator(
        '#chapter-reader .reader-pane.is-active [data-verse="16"] .verse-text'
    ).click()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 16"
    )
    _scroll_verse_to_center(page, 16)

    anchor_before = page.evaluate("() => window.BHFReader.captureReadingAnchor()")
    assert anchor_before and anchor_before.get("verse"), anchor_before
    selection_before = _selection_state(page)
    translation_before = page.locator('[data-testid="translation-select"]').input_value()
    book_before = page.locator('[data-testid="book-select"]').input_value()
    chapter_before = page.locator('[data-testid="chapter-input"]').input_value()
    before_layout = page.evaluate(
        """() => {
          const column = document.querySelector('.reader-column').getBoundingClientRect();
          const companion = document.querySelector('[data-study-companion]').getBoundingClientRect();
          return {column: column.toJSON(), companion: companion.toJSON()};
        }"""
    )

    _capture(page, "reader-01-desktop-companion-expanded.png")

    minimize = page.locator(".companion-minimize-button")
    expect(minimize).to_be_visible()
    expect(minimize).to_be_enabled()
    minimize.click()
    expect(panel).to_have_attribute("data-companion-state", "minimized")
    assert page.locator("body").evaluate("body => body.classList.contains('companion-minimized')")
    expect(panel).to_be_hidden()

    restore = page.locator('[data-testid="companion-restore-control"]')
    expect(restore).to_be_visible()
    expect(restore).to_have_attribute("aria-controls", "study-panel")
    page.wait_for_function(
        "() => document.activeElement?.matches('[data-companion-restore-control]')"
    )

    after_layout = page.evaluate(
        """() => {
          const column = document.querySelector('.reader-column').getBoundingClientRect();
          const root = document.documentElement;
          return {
            column: column.toJSON(),
            innerWidth: window.innerWidth,
            scrollWidth: root.scrollWidth,
            clientWidth: root.clientWidth,
          };
        }"""
    )
    assert after_layout["column"]["width"] > before_layout["column"]["width"] + 80, (
        before_layout,
        after_layout,
    )
    assert after_layout["column"]["width"] <= 960.5, after_layout
    column_center = after_layout["column"]["left"] + after_layout["column"]["width"] / 2
    assert abs(column_center - after_layout["innerWidth"] / 2) <= 24, after_layout
    assert after_layout["scrollWidth"] <= after_layout["clientWidth"], after_layout

    anchor_after = page.evaluate("() => window.BHFReader.captureReadingAnchor()")
    assert anchor_after and anchor_after["verse"] == anchor_before["verse"], anchor_after
    assert abs(anchor_after["ratio"] - anchor_before["ratio"]) <= 0.08, (
        anchor_before,
        anchor_after,
    )
    selection_after = _selection_state(page)
    assert selection_after["startVerse"] == selection_before["startVerse"] == 16
    assert selection_after["selectedVerses"] == selection_before["selectedVerses"]
    assert selection_after["book"] == selection_before["book"]
    assert selection_after["chapter"] == selection_before["chapter"]
    assert page.locator('[data-testid="translation-select"]').input_value() == translation_before
    assert page.locator('[data-testid="book-select"]').input_value() == book_before
    assert page.locator('[data-testid="chapter-input"]').input_value() == chapter_before

    _capture(page, "reader-02-desktop-companion-minimized.png")

    restore.click()
    expect(panel).to_have_attribute("data-companion-state", "study")
    expect(panel).to_be_visible()
    expect(restore).to_be_hidden()
    assert not page.locator("body").evaluate("body => body.classList.contains('companion-minimized')")
    wait_for_panel_animations_idle(page)
    assert _selection_state(page)["selectedVerses"] == selection_before["selectedVerses"]
    restored_anchor = page.evaluate("() => window.BHFReader.captureReadingAnchor()")
    assert restored_anchor and restored_anchor["verse"] == anchor_before["verse"]

    # Minimizing from the expanded workspace restores that workspace state.
    page.locator('[data-companion-state-control="full"]').click()
    expect(panel).to_have_attribute("data-companion-state", "full")
    page.locator(".companion-minimize-button").click()
    expect(panel).to_have_attribute("data-companion-state", "minimized")
    page.locator('[data-testid="companion-restore-control"]').click()
    expect(panel).to_have_attribute("data-companion-state", "full")
    page.locator('[data-companion-state-control="full"]').click()
    expect(panel).to_have_attribute("data-companion-state", "study")


def test_reader_appearance_dropdown_fonts_range_and_persistence(
    page, explorer_app_base_url
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, explorer_app_base_url)
    set_theme(page, "light")

    _open_appearance(page)
    dialog = page.locator('[data-reader-appearance-dialog]')
    font_select = dialog.locator('[data-testid="reader-appearance-font"]')
    size_slider = dialog.locator('[data-testid="reader-appearance-font-size"]')
    size_output = dialog.locator("[data-reader-appearance-font-size-value]")

    assert font_select.evaluate(
        "select => Array.from(select.options).map(option => option.value)"
    ) == EXPECTED_FONT_VALUES
    assert font_select.evaluate(
        "select => Array.from(select.options).map(option => option.textContent.trim())"
    ) == EXPECTED_FONT_LABELS
    expect(size_slider).to_have_attribute("min", "15")
    expect(size_slider).to_have_attribute("max", "48")
    expect(size_slider).to_have_value("18")
    expect(size_output).to_have_text("18 px")
    expect(dialog.locator("[data-reader-appearance-font-size-decrease]")).to_be_enabled()
    expect(dialog.locator("[data-reader-appearance-font-size-increase]")).to_be_enabled()

    # Keyboard focus order and native select labeling.
    expect(page.get_by_label("Scripture reading font")).to_have_count(1)
    font_select.focus()
    expect(font_select).to_be_focused()
    page.keyboard.press("Tab")
    expect(dialog.locator("[data-reader-appearance-font-size-decrease]")).to_be_focused()
    page.keyboard.press("Tab")
    expect(size_slider).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(size_slider).to_have_value("19")
    expect(size_output).to_have_text("19 px")
    page.keyboard.press("ArrowLeft")
    expect(size_slider).to_have_value("18")
    expect(size_output).to_have_text("18 px")

    # Step buttons and range keyboard controls cover the full 15-48 px range.
    dialog.locator("[data-reader-appearance-font-size-increase]").click()
    expect(size_slider).to_have_value("19")
    expect(size_output).to_have_text("19 px")
    dialog.locator("[data-reader-appearance-font-size-decrease]").click()
    expect(size_slider).to_have_value("18")
    size_slider.focus()
    page.keyboard.press("End")
    expect(size_slider).to_have_value("48")
    expect(size_output).to_have_text("48 px")
    expect(size_slider).to_have_attribute("aria-valuetext", "48 pixels")
    expect(dialog.locator("[data-reader-appearance-font-size-increase]")).to_be_disabled()
    page.keyboard.press("Home")
    expect(size_slider).to_have_value("15")
    expect(size_output).to_have_text("15 px")
    expect(dialog.locator("[data-reader-appearance-font-size-decrease]")).to_be_disabled()

    # Reset defaults remains functional.
    dialog.locator('[data-testid="reader-appearance-reset"]').click()
    expect(size_slider).to_have_value("18")
    expect(size_output).to_have_text("18 px")
    expect(font_select).to_have_value("classic-serif")
    expect(dialog.locator("[data-reader-appearance-line-height]")).to_have_value("1.8")

    # OpenDyslexic self-hosted webfont loads only after it is selected.
    font_select.select_option("opendyslexic")
    page.evaluate("() => document.fonts.load('24px \"BHF OpenDyslexic\"')")
    page.wait_for_function(
        "() => document.fonts.check('24px \"BHF OpenDyslexic\"')"
    )
    preview = dialog.locator("[data-reader-appearance-preview]")
    assert "BHF OpenDyslexic" in preview.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )
    assert "BHF OpenDyslexic" in page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )
    size_slider.focus()
    page.keyboard.press("End")
    expect(size_output).to_have_text("48 px")
    dialog.locator("[data-testid=\"reader-appearance-done\"]").click()
    expect(dialog).to_be_hidden()
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"

    # Preferences persist across reloads, chapter navigation, translation changes,
    # and reader mode.
    page.reload(wait_until="load")
    _wait_reader_ready(page)
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"
    assert "BHF OpenDyslexic" in page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )

    select_passage(page, "John", "2")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().chapter === 2"
    )
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"

    _wait_translations_loaded(page)
    page.locator('[data-testid="translation-select"]').select_option("asv")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().translation === 'asv'"
    )
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"
    assert "BHF OpenDyslexic" in page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )

    page.locator('[data-testid="reader-controls-trigger"]').click()
    page.locator('[data-testid="mobile-reader-mode-toggle"]').click()
    page.wait_for_function(
        "() => document.body.classList.contains('reader-mode')"
    )
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"
    page.keyboard.press("Escape")
    page.wait_for_function(
        "() => !document.body.classList.contains('reader-mode')"
    )

    # Reset defaults persists a clean default state after reload.
    _open_appearance(page)
    dialog.locator('[data-testid="reader-appearance-reset"]').click()
    dialog.locator('[data-testid="reader-appearance-done"]').click()
    expect(dialog).to_be_hidden()
    page.reload(wait_until="load")
    _wait_reader_ready(page)
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "18px"
    assert "BHF OpenDyslexic" not in page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )

    # Capture required appearance screenshots.
    _open_appearance(page)
    font_select.select_option("opendyslexic")
    page.evaluate("() => document.fonts.load('24px \"BHF OpenDyslexic\"')")
    page.wait_for_function(
        "() => document.fonts.check('24px \"BHF OpenDyslexic\"')"
    )
    _set_font_size_via_keyboard(page, size_slider, 24)
    expect(size_output).to_have_text("24 px")
    dialog.locator('[data-testid="reader-appearance-done"]').click()
    expect(dialog).to_be_hidden()
    _capture(page, "reader-04-opendyslexic-reading.png")

    _open_appearance(page)
    font_select.select_option("atkinson-hyperlegible")
    page.evaluate("() => document.fonts.load('24px \"BHF Atkinson Hyperlegible\"')")
    page.wait_for_function(
        "() => document.fonts.check('24px \"BHF Atkinson Hyperlegible\"')"
    )
    _set_font_size_via_keyboard(page, size_slider, 24)
    expect(size_output).to_have_text("24 px")
    dialog.locator('[data-testid="reader-appearance-done"]').click()
    expect(dialog).to_be_hidden()
    _capture(page, "reader-05-atkinson-hyperlegible-reading.png")

    _open_appearance(page)
    font_select.select_option("classic-serif")
    size_slider.focus()
    page.keyboard.press("End")
    expect(size_output).to_have_text("48 px")
    dialog.locator('[data-testid="reader-appearance-done"]').click()
    expect(dialog).to_be_hidden()
    page.locator(".companion-minimize-button").click()
    expect(page.locator("[data-study-companion]")).to_have_attribute(
        "data-companion-state", "minimized"
    )
    page.evaluate("() => window.scrollTo(0, 0)")
    page.wait_for_timeout(60)
    _capture(page, "reader-06-scripture-48px-desktop.png")
    page.locator('[data-testid="companion-restore-control"]').click()
    expect(page.locator("[data-study-companion]")).to_have_attribute(
        "data-companion-state", "study"
    )

    _open_appearance(page)
    font_select.select_option("classic-serif")
    size_slider.focus()
    page.keyboard.press("Home")
    expect(size_output).to_have_text("15 px")
    # Expanded dropdown screenshot. Native select popups are OS-rendered, so
    # focus the control and temporarily expose its option list in-page.
    page.evaluate(
        """() => {
          const select = document.querySelector('[data-testid="reader-appearance-font"]');
          select.focus();
          select.size = select.options.length;
          select.style.minHeight = 'auto';
        }"""
    )
    _capture(page, "reader-03-expanded-font-dropdown.png")
    page.evaluate(
        """() => {
          const select = document.querySelector('[data-testid="reader-appearance-font"]');
          select.size = 1;
          select.style.minHeight = '';
          select.value = 'classic-serif';
        }"""
    )
    dialog.locator('[data-testid="reader-appearance-reset"]').click()
    dialog.locator('[data-testid="reader-appearance-done"]').click()
    expect(dialog).to_be_hidden()

def test_reader_accessibility_responsive_48px_touch_keyboard_and_themes(
    page, public_app_base_url
):
    page.set_viewport_size({"width": 1440, "height": 1000})
    open_home(page, public_app_base_url)
    _set_preferences(page, font="atkinson-hyperlegible", font_size=48, line_height=1.8)
    page.wait_for_function(
        "() => document.fonts.check('48px \"BHF Atkinson Hyperlegible\"')"
    )

    for width, height in [(320, 720), (375, 812), (390, 844), (768, 1024), (1440, 1100)]:
        set_viewport(page, width, height, width <= 900)
        page.wait_for_timeout(60)
        metrics = _size_and_overflow_metrics(page)
        assert metrics["fontSize"] == "48px", (width, metrics)
        assert metrics["scrollWidth"] <= metrics["clientWidth"], (width, metrics)
        assert metrics["bodyScrollWidth"] <= metrics["clientWidth"] + 1, (width, metrics)
        assert metrics["chapterTextScrollWidth"] <= metrics["chapterTextClientWidth"] + 4, (
            width,
            metrics,
        )
        assert not metrics["outsideHorizontal"], (width, metrics)
        assert metrics["textLeft"] >= -1, (width, metrics)
        assert metrics["textRight"] <= width + 1, (width, metrics)

        _open_appearance(page)
        targets = _dialog_touch_targets(page)
        assert targets, width
        too_small = [
            target
            for target in targets
            if target["width"] < 43.5 or target["height"] < 43.5
        ]
        assert not too_small, (width, too_small)

        # Keyboard navigation and visible focus rings inside the dialog.
        dialog = page.locator('[data-reader-appearance-dialog]')
        dialog.locator('[data-testid="reader-appearance-done"]').focus()
        page.keyboard.press("Shift+Tab")
        focused = page.evaluate(
            """() => {
              const element = document.activeElement;
              if (!element) return null;
              const style = getComputedStyle(element);
              return {
                testid: element.dataset.testid || '',
                outlineStyle: style.outlineStyle,
                outlineWidth: style.outlineWidth,
              };
            }"""
        )
        assert focused["outlineStyle"] != "none" and focused["outlineWidth"] != "0px", (
            width,
            focused,
        )
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

        if width == 390:
            _capture(page, "reader-07-scripture-48px-mobile.png")

    # 200% browser zoom is represented by a 720x500 CSS viewport at 48 px.
    set_viewport(page, 720, 500, False)
    zoom_metrics = _size_and_overflow_metrics(page)
    assert zoom_metrics["fontSize"] == "48px", zoom_metrics
    assert zoom_metrics["scrollWidth"] <= zoom_metrics["clientWidth"], zoom_metrics
    assert not zoom_metrics["outsideHorizontal"], zoom_metrics

    # Light and dark themes keep the 48 px Scripture readable and unclipped.
    for theme in ("light", "dark"):
        set_theme(page, theme)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(60)
        metrics = _size_and_overflow_metrics(page)
        assert metrics["scrollWidth"] <= metrics["clientWidth"], (theme, metrics)
        colors = page.evaluate(
            """() => {
              const text = getComputedStyle(document.querySelector('#chapter-reader .chapter-text'));
              const page = getComputedStyle(document.body);
              return {color: text.color, background: page.backgroundColor};
            }"""
        )
        assert colors["color"] and colors["color"] != colors["background"], (theme, colors)

    # Mobile navigation and companion behavior remain intact; minimize is desktop-only.
    set_viewport(page, 390, 844, True)
    assert not page.locator(".companion-minimize-button").is_visible()
    expect(page.locator('[data-testid="companion-restore-control"]')).to_be_hidden()
    page.locator(
        '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
    ).click()
    page.wait_for_function(
        "() => window.BHFStudyCompanion?.getState?.().state === 'peek'"
    )
    page.locator('.companion-peek[data-companion-state-control="study"]').click()
    expect(page.locator("[data-study-companion]")).to_have_attribute(
        "data-companion-state", "study"
    )
    assert not page.locator(".companion-minimize-button").is_visible()
    page.locator('[data-companion-state-control="closed"]').click()
    expect(page.locator("[data-study-companion]")).to_have_attribute(
        "data-companion-state", "closed"
    )


def test_word_study_interlinear_is_preserved_with_large_custom_appearance(
    page, public_app_base_url
):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    _set_preferences(page, font="opendyslexic", font_size=48, line_height=1.8)
    page.wait_for_function(
        "() => document.fonts.check('48px \"BHF OpenDyslexic\"')"
    )

    page.locator(
        '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
    ).click()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 1"
    )
    word_study = page.locator('[data-passage-action="word_study"]')
    expect(word_study).to_be_visible()
    word_study.click()

    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    expect(
        article.locator("[data-interlinear-host] [data-interlinear-verse]").first
    ).to_be_visible(timeout=30000)
    assert page.locator("#chapter-reader .chapter-text").first.evaluate(
        "element => getComputedStyle(element).fontSize"
    ) == "48px"
    interlinear_font = article.evaluate(
        "element => getComputedStyle(element).fontFamily"
    )
    assert "BHF OpenDyslexic" not in interlinear_font, interlinear_font
    tokens = article.locator("[data-interlinear-token]")
    assert tokens.count() > 0
    assert page.evaluate(
        "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )


def test_offline_pwa_precaches_self_hosted_reader_fonts(
    page, public_app_base_url
):
    set_viewport(page, 1440, 1000, False)
    open_home(page, public_app_base_url)
    page.evaluate(
        "() => navigator.serviceWorker?.ready?.then(() => true) || false"
    )
    page.evaluate(
        """async () => {
          if (navigator.serviceWorker) {
            const registration = await navigator.serviceWorker.ready;
            return Boolean(registration.active);
          }
          return false;
        }"""
    )
    page.reload(wait_until="load")
    _wait_reader_ready(page)
    page.wait_for_function(
        "() => Boolean(navigator.serviceWorker?.controller)", timeout=45000
    )
    cached_fonts = page.evaluate(
        """async () => {
          const cache = await caches.open('bhf-static-v91');
          const requests = await cache.keys();
          return requests
            .map((request) => request.url)
            .filter((url) => url.includes('/static/fonts/'))
            .map((url) => new URL(url).pathname);
        }"""
    )
    for font_file in (
        "opendyslexic-regular.woff2",
        "atkinson-hyperlegible-regular.woff2",
        "lexend-regular.woff2",
        "literata-regular.woff2",
        "source-serif-4-regular.woff2",
    ):
        assert f"/static/fonts/{font_file}" in cached_fonts, cached_fonts

    _set_preferences(page, font="opendyslexic", font_size=48, line_height=1.8)
    page.wait_for_function(
        "() => document.fonts.check('48px \"BHF OpenDyslexic\"')"
    )
    page.context.set_offline(True)
    try:
        page.reload(wait_until="load")
        _wait_reader_ready(page)
        page.wait_for_function(
            "() => document.fonts.check('48px \"BHF OpenDyslexic\"')"
        )
        assert page.locator("#chapter-reader .chapter-text").first.evaluate(
            "element => getComputedStyle(element).fontSize"
        ) == "48px"
        assert "BHF OpenDyslexic" in page.locator("#chapter-reader .chapter-text").first.evaluate(
            "element => getComputedStyle(element).fontFamily"
        )
    finally:
        page.context.set_offline(False)
