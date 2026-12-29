from __future__ import annotations

import json
import re
import time

import pytest
import requests as requests_lib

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

LEXICON_PACK_URL = "/static/data/lexicon/lexicon-pack.json.gz"
PACK_VERSION = "lx6-67b3b000bef50a0c"
PACK_SHA256 = "29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9"


def _select_verse(page, verse: int = 1) -> None:
    page.locator(
        f'#chapter-reader .reader-pane.is-active [data-verse="{verse}"] .verse-text'
    ).click()
    page.wait_for_function(
        "verse => window.BHFStudySelection?.getState?.().startVerse === verse",
        arg=verse,
    )


def _select_verse_range(page, first: int, last: int) -> None:
    _select_verse(page, first)
    page.locator(
        f'#chapter-reader .reader-pane.is-active [data-verse="{last}"] .verse-text'
    ).click(modifiers=["Shift"])
    page.wait_for_function(
        "verses => JSON.stringify(window.BHFStudySelection?.getState?.().selectedVerses || []) === JSON.stringify(verses)",
        arg=list(range(first, last + 1)),
    )


def _open_word_study(page) -> None:
    button = page.locator('[data-passage-action="word_study"]')
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.click()


def _open_interlinear(page, book: str, chapter: int, verse: int = 1):
    select_passage(page, book, chapter)
    _select_verse(page, verse)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    expect(article.locator("[data-interlinear-host] [data-interlinear-verse]").first).to_be_visible(
        timeout=30000
    )
    return panel, article



def _scroll_interlinear_top(page) -> None:
    page.evaluate(
        """() => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          if (!article) return;
          let node = article.parentElement;
          while (node) {
            const style = getComputedStyle(node);
            if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 2) {
              node.scrollTop = 0;
              break;
            }
            node = node.parentElement;
          }
          window.scrollTo(0, 0);
        }"""
    )


def _scroll_selected_heading_center(page) -> None:
    page.evaluate(
        """() => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          const heading = article?.querySelector('[data-word-study-selected-heading]');
          if (!heading) return;
          let node = heading.parentElement;
          while (node) {
            const style = getComputedStyle(node);
            if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 2) {
              const delta = heading.getBoundingClientRect().top - node.getBoundingClientRect().top;
              node.scrollTop += delta - 80;
              return;
            }
            node = node.parentElement;
          }
          heading.scrollIntoView({block: 'center'});
        }"""
    )


def _scroll_to_verse_start(page) -> None:
    page.evaluate(
        """() => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          const verse = article?.querySelector('.interlinear-verse');
          if (!verse) return;
          let node = verse.parentElement;
          while (node) {
            const style = getComputedStyle(node);
            if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 2) {
              const delta = verse.getBoundingClientRect().top - node.getBoundingClientRect().top;
              node.scrollTop += delta - 76;
              return;
            }
            node = node.parentElement;
          }
          verse.scrollIntoView({block: 'start'});
        }"""
    )

def _token(article, position: int, reference: str | None = None):
    scope = article.locator('[data-interlinear-flow]')
    selector = f'[data-interlinear-token][data-word-position="{position}"]'
    if reference:
        selector += f'[data-reference="{reference}"]'
    return scope.locator(selector).first


def _token_form(article, position: int):
    return _token(article, position).locator(".interlinear-token-form")


def _word(article, word_index: int):
    return article.locator(
        f'[data-interlinear-flow] [data-interlinear-word][data-word-index="{word_index}"]'
    ).first


def _wait_complete_detail(article):
    detail = article.locator("[data-word-study-selected-detail]")
    expect(detail).to_have_attribute("data-hydration-state", "complete", timeout=30000)
    return detail


def _flow_text(page, article, order: str = "translation") -> str:
    return page.evaluate(
        """({order}) => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          if (!article) return '';
          const flow = article.querySelector(`[data-interlinear-flow="${order}"]`);
          if (!flow) return '';
          if (order === 'translation') {
            let text = '';
            for (const child of flow.children) {
              if (child.matches('.interlinear-text-gap')) text += child.textContent || '';
              else {
                const word = child.querySelector('[data-interlinear-word]');
                text += word ? word.textContent || '' : '';
              }
            }
            return text.replace(/\\s+/g, ' ').trim();
          }
          return Array.from(flow.querySelectorAll('[data-interlinear-token] .interlinear-token-form'))
            .map((el) => el.textContent || '')
            .join(' ')
            .replace(/\\s+/g, ' ')
            .trim();
        }""",
        {"order": order},
    )


def _identities(page, order: str = "translation") -> list[str]:
    return page.evaluate(
        """({order}) => Array.from(
          document.querySelectorAll(
            `#lexicon-panel [data-interlinear-word-study] [data-interlinear-flow="${order}"] [data-interlinear-token]`
          )
        ).map((button) => button.getAttribute('data-token-identity') || '')""",
        {"order": order},
    )


def test_lx7_john_1_1_distinct_logos_chooser_confirmation_modes_and_screenshots(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    panel, article = _open_interlinear(page, "John", 1, 1)

    # Compact interlinear is the default; the old token-card list is only an
    # optional alternate view and starts collapsed.
    assert article.get_attribute("data-order") == "translation"
    expect(article.locator('[data-testid="interlinear-order-translation"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(article.locator('[data-testid="interlinear-order-original"]')).to_have_attribute(
        "aria-pressed", "false"
    )
    expect(article.locator(".interlinear-instructions")).to_contain_text(
        "Multiple possible original-language words may match one English word"
    )
    expect(article.locator("[data-interlinear-guardrail]")).to_contain_text(
        "PLAISIO does not infer a token from English word position"
    )
    expect(article.locator("[data-interlinear-token-list]")).to_be_hidden()
    expect(article.locator("[data-interlinear-toggle-token-list]")).to_have_attribute(
        "aria-expanded", "false"
    )
    expect(article.locator("[data-interlinear-flow]")).to_have_count(1)
    assert len(_identities(page, "translation")) == 17
    assert article.locator('[data-testid="word-study-english-word"]').count() == 17
    assert _flow_text(page, article) == (
        "In the beginning was the Word, and the Word was with God, and the Word was God."
    )
    logos = article.locator(
        '[data-interlinear-flow] [data-interlinear-token][data-strongs="G3056"]'
    )
    assert logos.count() == 3
    positions = sorted(
        int(logos.nth(index).get_attribute("data-word-position")) for index in range(3)
    )
    assert positions == [5, 8, 17]
    identities = [
        logos.nth(index).get_attribute("data-token-identity") for index in range(3)
    ]
    assert len(set(identities)) == 3
    assert all(identity.startswith("John 1:1|") and identity.endswith("|greek") for identity in identities)

    # Selecting an English word with multiple candidates opens a compact chooser
    # and requires explicit confirmation. Nothing is selected before confirmation.
    _word(article, 5).click()
    chooser = article.locator("[data-interlinear-chooser]")
    expect(chooser).to_be_visible()
    expect(chooser).to_contain_text("Choose an original-language candidate for “Word”")
    expect(chooser).to_contain_text("does not choose silently")
    candidates = chooser.locator('[data-interlinear-candidate="true"]')
    expect(candidates).to_have_count(3)
    candidate_positions = sorted(
        int(candidates.nth(index).get_attribute("data-word-position")) for index in range(3)
    )
    assert candidate_positions == [5, 8, 17]
    assert article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected').count() == 0
    expect(article.locator("[data-word-study-selected-detail]")).to_contain_text(
        "Select an original-language token or an English word"
    )
    chooser.scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-ambiguous-chooser-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-ambiguous-chooser-dark.png")
    set_theme(page, "light")

    chooser.locator('[data-testid="interlinear-chooser-cancel"]').click()
    expect(chooser).to_be_hidden()
    assert article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected').count() == 0

    # Confirm the middle logos (position 8) explicitly from the chooser.
    _word(article, 5).click()
    expect(chooser).to_be_visible()
    chooser.locator(
        '[data-interlinear-candidate="true"][data-word-position="8"]'
    ).click()
    expect(chooser).to_be_hidden()
    selected = article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')
    expect(selected).to_have_count(1)
    assert selected.get_attribute("data-word-position") == "8"
    expect(selected).to_have_attribute("data-user-confirmed", "true")
    expect(article.locator('[data-interlinear-group][data-associated="true"]')).to_have_count(1)
    expect(
        article.locator(
            '[data-interlinear-group][data-word-start="5"][data-associated="true"]'
        )
    ).to_be_visible()
    expect(article.locator('[data-testid="interlinear-confirmed-badge"]')).to_contain_text(
        "User-confirmed"
    )
    detail = _wait_complete_detail(article)
    expect(detail).to_contain_text("λόγος")
    expect(detail).to_contain_text("G3056")
    # Progressive scholarly sections are not expanded automatically.
    assert detail.locator("details[open]").count() == 0
    expect(article.locator("[data-interlinear-association-note]")).to_contain_text(
        "User-confirmed association"
    )
    assert "Selected λόγος" in article.locator("[data-interlinear-announcer]").inner_text()
    assert "G3056" in article.locator("[data-interlinear-announcer]").inner_text()

    # Reader synchronization stays tied to this identity.
    reader_state = page.evaluate("() => window.BHFStudySelection?.getState?.()")
    selected_word = reader_state.get("selectedWord") or {}
    assert selected_word.get("wordPosition") == 8, selected_word
    assert selected_word.get("tokenReference") == "John 1:1", selected_word
    assert selected_word.get("language") == "greek", selected_word
    expect(
        page.locator('#chapter-reader .reader-pane.is-active [data-verse="1"]')
    ).to_have_attribute("data-word-study-link", "true")

    # Clicking each distinct logos selects only that occurrence and highlights
    # only its associated English span.
    for position, word_index in ((5, 5), (17, 14)):
        _token(article, position).click()
        selected = article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')
        expect(selected).to_have_count(1)
        assert selected.get_attribute("data-word-position") == str(position)
        expect(
            article.locator(
                f'[data-interlinear-group][data-word-start="{word_index}"][data-associated="true"]'
            )
        ).to_be_visible()
        expect(article.locator('[data-interlinear-group][data-associated="true"]')).to_have_count(1)
        detail = _wait_complete_detail(article)
        expect(detail).to_contain_text("G3056")
        assert detail.locator(".word-study-fact").filter(has_text="Strong's").count() >= 1
        reader_state = page.evaluate("() => window.BHFStudySelection?.getState?.()")
        assert (reader_state.get("selectedWord") or {}).get("wordPosition") == position
        expect(article.locator("[data-interlinear-association-note]")).to_contain_text(
            "Verified token identity"
        )
        if position == 17:
            expect(_token(article, 17)).to_have_attribute("data-reordered", "true")
            expect(article.locator("[data-interlinear-association-note]")).to_contain_text(
                "probable alignment candidate"
            )

    # Capture the selected-word detail and expanded scholarly definitions in light/dark.
    _token(article, 5).click()
    detail = _wait_complete_detail(article)
    article.locator("[data-word-study-selected-panel]").scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-selected-word-details-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-selected-word-details-dark.png")
    set_theme(page, "light")
    depth = detail.locator(".word-study-depth")
    expect(depth).to_have_attribute("data-depth-status", "expanded")
    senses = depth.locator('[data-depth-section="expanded-senses"]')
    senses.locator(":scope > summary").click()
    expect(senses).to_contain_text("Expanded lexical senses and definitions")
    expect(senses).to_contain_text("TBESG word")
    senses.scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-expanded-definitions-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-expanded-definitions-dark.png")
    set_theme(page, "light")

    # Translation order vs original-language order preserve identities, selection,
    # and scholarly detail.
    _token(article, 17).click()
    _wait_complete_detail(article)
    translation_identities = _identities(page, "translation")
    detail_before = article.locator("[data-word-study-selected-detail]").inner_text()
    article.locator('[data-testid="interlinear-order-original"]').click()
    expect(article).to_have_attribute("data-order", "original")
    expect(article.locator('[data-testid="interlinear-order-original"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    flow = article.locator('[data-interlinear-flow="original"]')
    expect(flow).to_have_attribute("data-order-direction", "ltr")
    expect(flow).to_have_attribute("lang", "el")
    expect(flow).to_have_attribute("dir", "ltr")
    assert set(_identities(page, "original")) == set(translation_identities)
    assert "Reordered (heuristic)" in flow.inner_text()
    assert "Word" in flow.inner_text()
    selected = article.locator('[data-interlinear-flow="original"] [data-interlinear-token].is-selected')
    expect(selected).to_have_count(1)
    assert selected.get_attribute("data-word-position") == "17"
    expect(selected.locator(".interlinear-original-rendering")).to_contain_text("Word")
    expect(article.locator("[data-word-study-selected-detail]")).to_contain_text("G3056")
    assert article.locator("[data-word-study-selected-detail]").inner_text() == detail_before
    article.locator('[data-interlinear-flow="original"]').scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-original-order-light.png")
    article.locator('[data-testid="interlinear-order-translation"]').click()
    expect(article).to_have_attribute("data-order", "translation")
    assert set(_identities(page, "translation")) == set(translation_identities)
    expect(
        article.locator('[data-interlinear-flow="translation"] [data-interlinear-token].is-selected')
    ).to_have_attribute("data-word-position", "17")
    expect(article.locator("[data-word-study-selected-detail]")).to_contain_text("G3056")

    # Detailed token list remains an optional alternate view, not the default.
    article.locator('[data-interlinear-toggle-token-list]').click()
    expect(article.locator('[data-interlinear-token-list]')).to_be_visible()
    expect(article.locator('[data-interlinear-token-list] .word-study-choice')).to_have_count(17)
    expect(article.locator('[data-interlinear-toggle-token-list]')).to_have_attribute(
        "aria-expanded", "true"
    )
    article.locator('[data-interlinear-toggle-token-list]').click()
    expect(article.locator('[data-interlinear-token-list]')).to_be_hidden()

    # Desktop Greek interlinear view, light and dark.
    article.locator(".interlinear-verse").first.scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-interlinear-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-greek-interlinear-dark.png")
    set_theme(page, "light")


def test_lx7_genesis_bara_elohim_hebrew_prefixes_particles_and_screenshots(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    panel, article = _open_interlinear(page, "Genesis", 1, 1)
    flow = article.locator('[data-interlinear-flow="translation"]')
    expect(flow).to_have_attribute("lang", "en")
    expect(flow).to_have_attribute("dir", "ltr")
    expect(article.locator(".interlinear-verse-meta")).to_contain_text("Right to left")
    assert _flow_text(page, article).startswith(
        "In the beginning God created the heaven and the earth."
    )
    # Six tokens are placed in the translation flow; the unmatched particle is
    # retained separately in the unmatched tokens section (7 total).
    assert len(_identities(page, "translation")) == 6
    # Hebrew forms carry RTL language attributes and retain prefixes/articles.
    for position in (1, 2, 3, 5, 6, 7):
        form = _token_form(article, position)
        expect(form).to_have_attribute("lang", "he")
        expect(form).to_have_attribute("dir", "rtl")
    for surface in ("בְּ/רֵאשִׁ֖ית", "בָּרָ֣א", "אֱלֹהִ֑ים", "הַ/שָּׁמַ֖יִם", "וְ/אֵ֥ת", "הָ/אָֽרֶץ"):
        assert surface in article.inner_text(), surface
    # The direct-object particle with no supported association remains visible.
    unmatched = article.locator('[data-interlinear-unmatched="true"]')
    expect(unmatched).to_be_visible()
    expect(unmatched).to_contain_text("not discarded")
    expect(unmatched.locator('[data-strongs="H853"]')).to_be_visible()

    # Selecting bara opens its lexical detail and highlights "created".
    _token(article, 2).click()
    detail = _wait_complete_detail(article)
    expect(article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')).to_have_count(1)
    assert article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected').get_attribute(
        "data-word-position"
    ) == "2"
    expect(detail).to_contain_text("בָּרָ֣א")
    expect(detail).to_contain_text("H1254")
    expect(article.locator('[data-interlinear-group][data-associated="true"]')).to_contain_text(
        "created"
    )
    expect(detail.locator('[data-testid="word-study-open-entry"]')).to_be_visible()
    expect(detail.locator('[data-testid="word-study-open-concordance"]')).to_be_visible()

    # Selecting elohim switches the single selection and its associated span.
    _token(article, 3).click()
    detail = _wait_complete_detail(article)
    expect(article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')).to_have_count(1)
    assert article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected').get_attribute(
        "data-word-position"
    ) == "3"
    expect(detail).to_contain_text("אֱלֹהִ֑ים")
    expect(detail).to_contain_text("H430")
    expect(article.locator('[data-interlinear-group][data-associated="true"]')).to_contain_text("God")
    assert (page.evaluate("() => window.BHFStudySelection?.getState?.()").get("selectedWord") or {}).get(
        "wordPosition"
    ) == 3

    # Each Hebrew token occurrence is distinct even when English words repeat.
    all_hebrew_identities = article.locator("[data-interlinear-token]").evaluate_all(
        "buttons => buttons.map(button => button.getAttribute('data-token-identity'))"
    )
    assert len(all_hebrew_identities) == 7
    assert len(set(all_hebrew_identities)) == 7

    article.locator(".interlinear-verse").first.scroll_into_view_if_needed()
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-hebrew-interlinear-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-hebrew-interlinear-dark.png")
    set_theme(page, "light")

    # Original-language order respects Hebrew RTL direction and canonical order.
    article.locator('[data-testid="interlinear-order-original"]').click()
    original = article.locator('[data-interlinear-flow="original"]')
    expect(original).to_have_attribute("data-order-direction", "rtl")
    expect(original).to_have_attribute("lang", "he")
    expect(original).to_have_attribute("dir", "rtl")
    assert original.evaluate("el => getComputedStyle(el).direction") == "rtl"
    original_positions = [
        int(value)
        for value in original.locator("[data-interlinear-token]").evaluate_all(
            "buttons => buttons.map(button => button.getAttribute('data-word-position'))"
        )
    ]
    assert original_positions == [1, 2, 3, 4, 5, 6, 7]
    # RTL flow puts the first DOM token to the right of the last token.
    boxes = original.locator("[data-interlinear-token]").evaluate_all(
        "buttons => buttons.map(button => button.getBoundingClientRect())"
    )
    assert boxes[0]["x"] > boxes[-1]["x"], boxes

    # Switch back and confirm the single-candidate English word flow.
    article.locator('[data-testid="interlinear-order-translation"]').click()
    _word(article, 4).click()  # "created" once
    detail = article.locator("[data-word-study-selected-detail]")
    expect(detail).to_contain_text("H1254", timeout=30000)
    expect(article.locator('[data-testid="interlinear-confirm-association"]')).to_be_visible()
    expect(article.locator("[data-interlinear-association-note]")).to_contain_text(
        "Probable lexical candidate"
    )
    confirm = article.locator('[data-testid="interlinear-confirm-association"]')
    confirm.click()
    expect(article.locator('[data-testid="interlinear-confirmed-badge"]')).to_contain_text(
        "User-confirmed"
    )
    expect(_token(article, 2)).to_have_attribute("data-user-confirmed", "true")
    expect(article.locator("[data-interlinear-association-note]")).to_contain_text(
        "User-confirmed association"
    )


def test_lx7_psalm_hesed_mobile_dark_touch_targets_and_study_companion_nav(
    page, public_app_base_url, artifacts_dir
):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    set_theme(page, "dark")
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    expect(article.locator("[data-interlinear-flow]")).to_be_visible()

    # Mobile Study Companion navigation/dock and close control remain present.
    expect(panel.locator('[data-testid="mobile-answer-close"]').first).to_be_visible()
    dock = page.locator(".app-dock")
    expect(dock).to_be_visible()
    for label in ("Bible", "My Study", "Explore", "More"):
        expect(dock).to_contain_text(label)

    _token(article, 3).click()
    detail = _wait_complete_detail(article)
    expect(detail).to_contain_text("H2617")
    expect(detail).to_contain_text("חֶסֶד")
    expect(article.locator('[data-interlinear-group][data-associated="true"]')).to_contain_text(
        "mercy"
    )
    assert (page.evaluate("() => window.BHFStudySelection?.getState?.()").get("selectedWord") or {}).get(
        "wordPosition"
    ) == 3

    # No horizontal page scrolling and no clipped Hebrew token forms.
    metrics = page.evaluate(
        """() => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          const tokens = Array.from(article.querySelectorAll('[data-interlinear-token]'));
          return {
            scrollWidth: document.documentElement.scrollWidth,
            clientWidth: document.documentElement.clientWidth,
            formOverflow: tokens.map((token) => getComputedStyle(token.querySelector('.interlinear-token-form')).overflow),
            clipped: tokens.some((token) => {
              const form = token.querySelector('.interlinear-token-form');
              const rect = form.getBoundingClientRect();
              return rect.left < -1 || rect.right > window.innerWidth + 1;
            }),
          };
        }"""
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    assert metrics["clipped"] is False, metrics
    assert all(value == "visible" for value in metrics["formOverflow"]), metrics

    # Interactive controls in the interlinear meet the 44px touch target minimum.
    small = page.evaluate(
        """() => {
          const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
          const selector = 'button, summary';
          return Array.from(article.querySelectorAll(selector))
            .filter((el) => {
              const style = getComputedStyle(el);
              const rect = el.getBoundingClientRect();
              return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
            })
            .map((el) => {
              const rect = el.getBoundingClientRect();
              return {
                label: (el.getAttribute('data-testid') || el.className || el.textContent || '').toString().slice(0, 80),
                width: Math.round(rect.width),
                height: Math.round(rect.height),
              };
            })
            .filter((item) => item.width < 44 || item.height < 44);
        }"""
    )
    assert small == [], small

    # Selected-word panel is reachable on mobile without offering horizontal scroll.
    _scroll_selected_heading_center(page)
    expect(article.locator("[data-word-study-selected-panel]")).to_be_in_viewport()
    detail_box = detail.bounding_box()
    assert detail_box and detail_box["x"] >= -1 and detail_box["x"] + detail_box["width"] <= 391

    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-hebrew-selected-details-dark.png")
    set_theme(page, "light")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-hebrew-selected-details-light.png")


def test_lx7_daniel_aramaic_rtl_mobile_and_desktop_screenshots(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    panel, article = _open_interlinear(page, "Daniel", 2, 4)
    flow = article.locator('[data-interlinear-flow="translation"]')
    expect(flow).to_have_attribute("lang", "en")
    expect(flow).to_have_attribute("dir", "ltr")
    expect(article.locator(".interlinear-verse-meta")).to_contain_text("Right to left")
    aramaic = article.locator(
        '[data-interlinear-flow] [data-interlinear-token][data-language="aramaic"]'
    )
    assert aramaic.count() > 0
    expect(aramaic.first.locator(".interlinear-token-form")).to_have_attribute("lang", "he")
    expect(aramaic.first.locator(".interlinear-token-form")).to_have_attribute("dir", "rtl")
    one_to_many = article.locator(
        '[data-interlinear-flow] [data-interlinear-group][data-relationship="one-to-many"]'
    )
    expect(one_to_many.first).to_contain_text("for ever")
    expect(one_to_many.first.locator('[data-interlinear-token][data-strongs="H5957"]')).to_be_visible()
    expect(article.locator('[data-interlinear-flow] [data-interlinear-group][data-relationship="many-to-one"]').first).to_be_visible()
    unmatched = article.locator('[data-interlinear-unmatched="true"]')
    expect(unmatched).to_be_visible()
    expect(unmatched.locator('[data-strongs="H762"]')).to_be_visible()

    article.locator('[data-testid="interlinear-order-original"]').click()
    original = article.locator('[data-interlinear-flow="original"]')
    expect(original).to_have_attribute("data-order-direction", "rtl")
    expect(original).to_have_attribute("dir", "rtl")
    expect(original).to_have_attribute("lang", "he")
    assert original.evaluate("el => getComputedStyle(el).direction") == "rtl"
    assert original.locator(".interlinear-original-rendering").first.get_attribute("lang") == "en"
    assert original.locator(".interlinear-original-rendering").first.get_attribute("dir") == "ltr"
    boxes = original.locator("[data-interlinear-token]").evaluate_all(
        "buttons => buttons.map(button => button.getBoundingClientRect())"
    )
    assert boxes[0]["x"] > boxes[-1]["x"], boxes

    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-desktop-aramaic-original-order-light.png")

    # Mobile Aramaic RTL view, light and dark, without horizontal overflow.
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    select_passage(page, "Daniel", 2)
    _select_verse(page, 4)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-interlinear-word-study]")).to_be_visible(timeout=30000)
    article = panel.locator("[data-interlinear-word-study]")
    expect(article.locator("[data-interlinear-flow]")).to_be_visible()
    article.locator('[data-testid="interlinear-order-original"]').click()
    expect(article.locator('[data-interlinear-flow="original"]')).to_have_attribute("dir", "rtl")
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    _scroll_to_verse_start(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-aramaic-interlinear-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-aramaic-interlinear-dark.png")


def test_lx7_edition_gap_no_equivalent_and_unresolved_handling(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 7)
    _select_verse(page, 53)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    gap = panel.locator("[data-interlinear-word-study]")
    expect(gap).to_be_visible(timeout=30000)
    expect(gap.locator('[data-interlinear-empty="true"]')).to_be_visible()
    expect(gap.locator("[data-interlinear-empty]")).to_have_attribute(
        "data-versification-status", "edition_gap"
    )
    expect(gap.locator("[data-testid='interlinear-versification-notice']")).to_contain_text(
        "edition_gap"
    )
    expect(gap.locator("[data-interlinear-flow]")).to_have_count(0)
    assert gap.locator("[data-interlinear-token]").count() == 0
    expect(gap.locator(".interlinear-gap-translation")).to_be_visible()
    assert "And every man went unto his own house" in gap.locator(".interlinear-gap-translation").inner_text()
    capture_screenshot(page, artifacts_dir / "lx7-desktop-edition-gap-light.png")

    select_passage(page, "Acts", 8)
    _select_verse(page, 37)
    _open_word_study(page)
    expect(panel.locator("[data-interlinear-word-study]")).to_be_visible(timeout=30000)
    no_equivalent = panel.locator("[data-interlinear-word-study]")
    expect(no_equivalent.locator('[data-interlinear-empty="true"]')).to_be_visible()
    expect(no_equivalent.locator("[data-interlinear-empty]")).to_have_attribute(
        "data-versification-status", "edition_gap"
    )
    expect(no_equivalent.locator("[data-interlinear-empty]")).to_contain_text(
        "no equivalent original-language verse"
    )
    assert no_equivalent.locator("[data-interlinear-token]").count() == 0
    assert "Philip" in no_equivalent.locator(".interlinear-gap-translation").inner_text()


def test_lx7_multiverse_selection_and_kjv_asv_translations(page, public_app_base_url):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse_range(page, 1, 2)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    verses = article.locator("[data-interlinear-verse]")
    expect(verses).to_have_count(2)
    expect(verses.nth(0)).to_have_attribute("data-reference", "John 1:1")
    expect(verses.nth(1)).to_have_attribute("data-reference", "John 1:2")
    identities = _identities(page, "translation")
    assert len(identities) == len(set(identities))
    assert all(
        identity.startswith("John 1:1|") or identity.startswith("John 1:2|")
        for identity in identities
    )
    first_verse_tokens = verses.nth(0).locator("[data-interlinear-token]")
    second_verse_tokens = verses.nth(1).locator("[data-interlinear-token]")
    assert first_verse_tokens.count() == 17
    assert second_verse_tokens.count() > 0
    # Selecting an original-language token in verse 2 does not highlight or
    # alter verse 1, and identities remain scoped to the selected verse.
    verse_two_token = second_verse_tokens.first
    verse_two_strongs = verse_two_token.get_attribute("data-strongs")
    verse_two_identity = verse_two_token.get_attribute("data-token-identity")
    assert verse_two_identity.startswith("John 1:2|")
    verse_two_token.click()
    detail = _wait_complete_detail(article)
    if verse_two_strongs:
        expect(detail).to_contain_text(verse_two_strongs)
    expect(verses.nth(0).locator("[data-interlinear-token].is-selected")).to_have_count(0)
    expect(verses.nth(1).locator("[data-interlinear-token].is-selected")).to_have_count(1)
    assert verses.nth(1).locator("[data-interlinear-token].is-selected").get_attribute(
        "data-token-identity"
    ) == verse_two_identity
    expect(verses.nth(0).locator('[data-interlinear-group][data-associated="true"]')).to_have_count(0)
    expect(verses.nth(1).locator('[data-interlinear-group][data-associated="true"]')).to_have_count(1)
    # Multi-verse token fetching is bounded to one request per verse and no
    # separate request per displayed word.
    # Switching order keeps verse boundaries and canonical order per verse.
    article.locator('[data-testid="interlinear-order-original"]').click()
    expect(article.locator('[data-interlinear-flow="original"]')).to_have_count(2)
    assert article.locator('[data-interlinear-flow="original"]').nth(0).locator(
        "[data-interlinear-token]"
    ).count() == 17
    original_identities = _identities(page, "original")
    assert set(original_identities) == set(identities)

    # Bundled ASV: Psalm 23:6 hesed aligns to "lovingkindness".
    page.locator('[data-testid="translation-select"]').select_option("asv")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().translation === 'asv'"
    )
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study(page)
    expect(panel.locator("[data-interlinear-word-study]")).to_be_visible(timeout=30000)
    asv = panel.locator("[data-interlinear-word-study]")
    expect(asv.locator("[data-interlinear-reference]")).to_contain_text("ASV")
    assert "lovingkindness" in _flow_text(page, asv)
    expect(asv.locator('[data-interlinear-flow] [data-interlinear-token][data-strongs="H2617"]')).to_be_visible()
    asv.locator('[data-interlinear-flow] [data-interlinear-token][data-strongs="H2617"]').click()
    detail = _wait_complete_detail(asv)
    expect(detail).to_contain_text("H2617")
    expect(asv.locator('[data-interlinear-group][data-associated="true"]')).to_contain_text(
        "lovingkindness"
    )
    # Restore the bundled default so later tests and screenshots start from KJV.
    page.locator('[data-testid="translation-select"]').select_option("kjv")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().translation === 'kjv'"
    )


def test_lx7_imported_translation_private_sentinel_stays_local(page, public_app_base_url):
    sentinel = "PRIVATE_LX7_TRANSLATION_SENTINEL_51d8"
    manual_xml = f"""
    <XMLBIBLE biblename="Device Local LX7 Test" language="en">
      <BIBLEBOOK bnumber="43" bname="John">
        <CHAPTER cnumber="1">
          <VERS vnumber="1">In the beginning {sentinel} was the Word, and the Word was with God, and the Word was God.</VERS>
        </CHAPTER>
      </BIBLEBOOK>
    </XMLBIBLE>
    """.strip()
    requests = []
    page.on("request", lambda request: requests.append(request))
    open_home(page, public_app_base_url)
    page.locator('[data-testid="translation-import-button"]').click()
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    dialog.locator("[data-translation-import-tab='manual']").click()
    dialog.locator("[data-translation-import-name]").fill("Device Local LX7 Test")
    dialog.locator("[data-translation-import-file]").set_input_files(
        {
            "name": "device-local-lx7-test.xml",
            "mimeType": "application/xml",
            "buffer": manual_xml.encode("utf-8"),
        }
    )
    dialog.locator("[data-translation-import-confirm]").check()
    dialog.locator("[data-translation-import-manual] button[type='submit']").click()
    expect(dialog).to_be_hidden()
    expect(page.locator('[data-testid="translation-select"]')).to_have_value(
        "device-local-lx7-test"
    )
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    assert sentinel in _flow_text(page, article)
    # Candidates and lexical detail still work from verified source tokens while
    # the private wording is displayed only on this device. The sentinel words
    # shift word indices, so locate the actual English word "Word".
    word_button = article.locator("[data-interlinear-word]").filter(
        has_text=re.compile(r"^Word$")
    ).first
    word_button.click()
    chooser = article.locator("[data-interlinear-chooser]")
    expect(chooser).to_be_visible()
    candidates = chooser.locator('[data-interlinear-candidate="true"]')
    expect(candidates).to_have_count(3)
    candidates.first.click()
    detail = _wait_complete_detail(article)
    expect(detail).to_contain_text("G3056")
    # The private sentinel never leaves the device in URLs, headers, or bodies.
    for request in requests:
        dump = f"{request.method} {request.url}\n{request.post_data or ''}\n{request.headers}"
        assert sentinel not in dump, dump
    token_requests = [r for r in requests if "/api/lexicon/verse-tokens" in r.url]
    assert len(token_requests) == 1, [r.url for r in token_requests]
    assert re.search(r"[?&]book=John&chapter=1&verse=1", token_requests[0].url)
    assert all(
        r.method == "GET" and not (r.post_data or "")
        for r in requests
        if "/api/lexicon/" in r.url
    )


def test_lx7_return_to_word_study_preserves_scroll_selection_order_and_focus(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    panel, article = _open_interlinear(page, "John", 1, 1)
    _token(article, 5).click()
    _wait_complete_detail(article)
    article.locator('[data-testid="interlinear-order-original"]').click()
    expect(article).to_have_attribute("data-order", "original")
    selected_identity = article.locator(
        '[data-interlinear-flow="original"] [data-interlinear-token].is-selected'
    ).get_attribute("data-token-identity")
    article.locator('[data-interlinear-flow="original"]').scroll_into_view_if_needed()
    page.evaluate("() => window.scrollTo(0, 140)")
    page.wait_for_timeout(100)
    before_scroll = page.evaluate("() => window.scrollY")

    # Open lexical entry and return without losing the interlinear selection.
    detail = article.locator("[data-word-study-selected-detail]")
    detail.locator('[data-testid="word-study-open-entry"]').click()
    expect(panel.locator('[data-testid="lexicon-entry-detail"]')).to_be_visible(timeout=30000)
    expect(panel.locator('[data-testid="lexicon-entry-detail"]')).to_contain_text("G3056")
    return_bar = page.locator('[data-testid="lexicon-return-to-word-study"]')
    expect(return_bar).to_be_visible()
    return_bar.click()
    expect(article).to_be_visible(timeout=30000)
    expect(panel.locator('[data-lexicon-workspace-root]')).to_be_hidden()
    expect(article).to_have_attribute("data-order", "original")
    selected = article.locator(
        '[data-interlinear-flow="original"] [data-interlinear-token].is-selected'
    )
    expect(selected).to_have_count(1)
    assert selected.get_attribute("data-token-identity") == selected_identity
    expect(detail).to_contain_text("G3056")
    page.wait_for_function(
        "identity => document.activeElement?.getAttribute('data-token-identity') === identity",
        arg=selected_identity,
    )
    restored_scroll = page.evaluate("() => window.scrollY")
    assert abs(restored_scroll - before_scroll) <= 2, (before_scroll, restored_scroll)

    # The same return bar restores focus after opening concordance.
    detail = article.locator("[data-word-study-selected-detail]")
    detail.locator('[data-testid="word-study-open-concordance"]').click()
    concordance = panel.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    expect(concordance).to_contain_text("G3056")
    return_bar = page.locator('[data-testid="lexicon-return-to-word-study"]')
    expect(return_bar).to_be_visible()
    return_bar.click()
    expect(article).to_be_visible(timeout=30000)
    expect(article.locator('[data-interlinear-flow="original"] [data-interlinear-token].is-selected')).to_have_attribute(
        "data-token-identity", selected_identity
    )
    page.wait_for_function(
        "identity => document.activeElement?.getAttribute('data-token-identity') === identity",
        arg=selected_identity,
    )


def test_lx7_offline_installed_pack_interlinear_zero_network_and_screenshots(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    installed = page.evaluate("() => window.BHFLexiconOfflinePack.install()")
    assert installed["installed"] is True
    assert installed["installedVersion"] == PACK_VERSION

    select_passage(page, "John", 1)
    _select_verse(page, 1)
    page.context.set_offline(True)
    offline_requests = []
    page.on("request", lambda request: offline_requests.append(request.url))
    try:
        assert page.evaluate("() => navigator.onLine") is False
        _open_word_study(page)
        panel = page.locator("#lexicon-panel")
        article = panel.locator("[data-interlinear-word-study]")
        expect(article).to_be_visible(timeout=30000)
        expect(article.locator("[data-interlinear-verse]")).to_have_count(1)
        assert len(_identities(page, "translation")) == 17
        _token(article, 5).click()
        detail = _wait_complete_detail(article)
        expect(detail).to_contain_text("λόγος")
        expect(detail).to_contain_text("G3056")
        expect(detail.locator('[data-testid="word-study-grammar"]')).to_contain_text(
            "Grammar in plain language"
        )
        expect(detail.locator('[data-testid="word-study-contextual-sense"]')).to_contain_text(
            "Divine Word or Logos"
        )
        expect(detail.locator(".word-study-depth")).to_have_attribute(
            "data-depth-status", "expanded"
        )
        expect(detail.locator('[data-testid="word-study-open-entry"]')).to_be_visible()
        expect(detail.locator('[data-testid="word-study-open-concordance"]')).to_be_visible()
        # Client-side candidate chooser works offline.
        _word(article, 5).click()
        chooser = article.locator("[data-interlinear-chooser]")
        expect(chooser).to_be_visible()
        expect(chooser.locator('[data-interlinear-candidate="true"]')).to_have_count(3)
        chooser.locator('[data-testid="interlinear-chooser-cancel"]').click()
        expect(chooser).to_be_hidden()
        wait_for_panel_animations_idle(page)
        capture_screenshot(page, artifacts_dir / "lx7-offline-word-study-light.png")
        set_theme(page, "dark")
        wait_for_panel_animations_idle(page)
        capture_screenshot(page, artifacts_dir / "lx7-offline-word-study-dark.png")
        set_theme(page, "light")

        # Open lexical entry offline and return to the preserved interlinear.
        detail.locator('[data-testid="word-study-open-entry"]').click()
        entry = panel.locator('[data-testid="lexicon-entry-detail"]')
        expect(entry).to_be_visible(timeout=30000)
        expect(entry).to_contain_text("G3056")
        return_bar = page.locator('[data-testid="lexicon-return-to-word-study"]')
        expect(return_bar).to_be_visible()
        return_bar.click()
        expect(article).to_be_visible(timeout=30000)
        expect(article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')).to_have_count(1)
        assert offline_requests == [], offline_requests
    finally:
        page.context.set_offline(False)


def test_lx7_performance_request_bounds_and_click_to_detail_latency(page, public_app_base_url):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    requests = []
    page.on("request", lambda request: requests.append(request))
    started = time.perf_counter()
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    expect(article.locator("[data-interlinear-verse]")).to_have_count(1)
    passage_render_ms = (time.perf_counter() - started) * 1000
    token_requests = [r for r in requests if "/api/lexicon/verse-tokens" in r.url]
    assert len(token_requests) == 1, [r.url for r in token_requests]
    assert all(r.method == "GET" and not (r.post_data or "") for r in token_requests)
    assert not [r for r in requests if "/api/study/actions" in r.url]
    assert not [r for r in requests if "/api/lexicon/entries/" in r.url]

    # Initial interlinear model + render latency on the actual John 1:1 payload.
    # Fetch the payload outside the browser request log so the user-flow request
    # bound (one token request for the whole verse) stays directly measurable.
    benchmark_payload = requests_lib.get(
        f"{public_app_base_url}/api/lexicon/verse-tokens?book=John&chapter=1&verse=1",
        timeout=15,
    ).json()
    render_latency = page.evaluate(
        """(payload) => {
          const text = document.querySelector('#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text')?.textContent || '';
          const alignmentEngine = window.BHFLexiconAlignment;
          const engine = window.BHFLexiconInterlinear;
          const samples = [];
          let html = '';
          for (let i = 0; i < 16; i += 1) {
            const start = performance.now();
            const alignment = alignmentEngine.alignVerse({tokens: payload.tokens || [], translationText: text, reference: 'John 1:1'});
            const model = engine.buildVerseModel({payload, alignment, translationText: text, reference: 'John 1:1', translationId: 'kjv', book: 'John', chapter: 1, verse: 1});
            html = engine.renderInterlinear({verses: [model], order: 'translation'});
            samples.push(performance.now() - start);
          }
          samples.shift();
          samples.sort((a, b) => a - b);
          return {medianMs: samples[Math.floor(samples.length / 2)], maxMs: samples[samples.length - 1], htmlLength: html.length};
        }""",
        benchmark_payload,
    )
    assert render_latency["htmlLength"] > 1000

    # Record the basic detail synchronously before lazy hydration replaces it.
    # A fast local detail response can complete before a locator assertion runs.
    page.evaluate(
        """() => {
          window.__lx7BasicDetailSeen = false;
          const article = document.querySelector('[data-interlinear-word-study]');
          const observer = new MutationObserver(() => {
            if (document.querySelector('[data-word-study-selected-detail] [data-interlinear-basic-detail]')) {
              window.__lx7BasicDetailSeen = true;
              observer.disconnect();
            }
          });
          observer.observe(article, {childList: true, subtree: true});
        }"""
    )
    basic_started = time.perf_counter()
    _token(article, 5).click()
    page.wait_for_function("() => window.__lx7BasicDetailSeen === true", timeout=5000)
    click_to_basic_ms = (time.perf_counter() - basic_started) * 1000
    detail = article.locator("[data-word-study-selected-detail]")
    expect(detail).to_have_attribute("data-hydration-state", "complete", timeout=30000)
    click_to_complete_ms = (time.perf_counter() - basic_started) * 1000
    expect(detail).to_contain_text("G3056")
    detail_requests = [r for r in requests if "/api/study/actions" in r.url]
    assert len(detail_requests) == 1, [r.url for r in detail_requests]
    assert len([r for r in requests if "/api/lexicon/verse-tokens" in r.url]) == 1
    assert not [r for r in requests if "/api/lexicon/entries/" in r.url]

    # A second token selection reuses cached token data and makes one bounded
    # lazy detail request, never a per-word request burst.
    _token(article, 8).click()
    expect(detail).to_have_attribute("data-hydration-state", "complete", timeout=30000)
    expect(detail).to_contain_text("G3056")
    assert len([r for r in requests if "/api/lexicon/verse-tokens" in r.url]) == 1
    assert len([r for r in requests if "/api/study/actions" in r.url]) == 2
    print(
        "LX7_PERF",
        json.dumps(
            {
                "passage_render_ms": round(passage_render_ms, 1),
                "initial_interlinear_render_median_ms": round(render_latency["medianMs"], 2),
                "initial_interlinear_render_max_ms": round(render_latency["maxMs"], 2),
                "click_to_basic_detail_ms": round(click_to_basic_ms, 1),
                "click_to_complete_detail_ms": round(click_to_complete_ms, 1),
            }
        ),
    )
    assert passage_render_ms < 5000, passage_render_ms
    assert render_latency["maxMs"] < 100, render_latency
    assert click_to_basic_ms < 1000, click_to_basic_ms
    assert click_to_complete_ms < 5000, click_to_complete_ms


def test_lx7_accessibility_keyboard_focus_names_language_contrast_and_viewports(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    panel, article = _open_interlinear(page, "John", 1, 1)
    flow = article.locator('[data-interlinear-flow="translation"]')

    # Accessible names and language attributes.
    first_token = _token(article, 1)
    token_label = first_token.get_attribute("aria-label") or ""
    assert "Strong's" in token_label
    assert "Greek" in token_label
    assert "alignment:" in token_label
    assert first_token.locator(".interlinear-token-form").get_attribute("lang") == "el"
    assert first_token.locator(".interlinear-token-form").get_attribute("dir") == "ltr"
    word_label = _word(article, 5).get_attribute("aria-label") or ""
    assert "English word" in word_label
    assert "candidates" in word_label
    expect(article.locator(".interlinear-toolbar")).to_have_attribute(
        "aria-label", "Word Study view controls"
    )
    expect(article.locator(".interlinear-order-toggle")).to_have_attribute(
        "aria-label", "Interlinear word order"
    )
    expect(flow).to_have_attribute("lang", "en")
    expect(flow).to_have_attribute("dir", "ltr")

    # Keyboard navigation reaches controls, visible focus rings are shown, and
    # Enter selects the focused token with a polite announcement.
    toolbar_button = article.locator('[data-testid="interlinear-order-translation"]')
    toolbar_button.focus()
    page.keyboard.press("Tab")
    focused_tag = page.evaluate(
        "() => ({tag: document.activeElement?.tagName, inside: Boolean(document.activeElement?.closest('[data-interlinear-word-study]'))})"
    )
    assert focused_tag["tag"] == "BUTTON" and focused_tag["inside"] is True, focused_tag
    keyboard_token = _token(article, 5)
    keyboard_token.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    assert page.evaluate(
        "() => document.activeElement?.getAttribute('data-word-position')"
    ) == "5"
    focus_style = page.evaluate(
        """() => {
          const el = document.activeElement;
          const style = getComputedStyle(el);
          return {outlineStyle: style.outlineStyle, outlineWidth: parseFloat(style.outlineWidth), boxShadow: style.boxShadow};
        }"""
    )
    assert focus_style["outlineStyle"] != "none" and focus_style["outlineWidth"] >= 2, focus_style
    page.keyboard.press("Enter")
    detail = _wait_complete_detail(article)
    expect(detail).to_contain_text("λόγος")
    expect(article.locator('[data-interlinear-flow] [data-interlinear-token].is-selected')).to_have_count(1)
    announcer = article.locator("[data-interlinear-announcer]")
    expect(announcer).to_contain_text("Selected")
    expect(announcer).to_contain_text("G3056")
    expect(announcer).to_contain_text("Greek")
    expect(announcer).to_contain_text("probable alignment candidate")

    # Original-language order for Hebrew has real RTL layout/order.
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study(page)
    hebrew_article = panel.locator("[data-interlinear-word-study]")
    expect(hebrew_article).to_be_visible(timeout=30000)
    hebrew_article.locator('[data-testid="interlinear-order-original"]').click()
    hebrew_flow = hebrew_article.locator('[data-interlinear-flow="original"]')
    expect(hebrew_flow).to_have_attribute("lang", "he")
    expect(hebrew_flow).to_have_attribute("dir", "rtl")
    assert hebrew_flow.evaluate("el => getComputedStyle(el).direction") == "rtl"
    boxes = hebrew_flow.locator("[data-interlinear-token]").evaluate_all(
        "buttons => buttons.map(button => button.getBoundingClientRect())"
    )
    assert boxes[0]["x"] > boxes[1]["x"], boxes[:3]
    assert abs(boxes[0]["y"] - boxes[1]["y"]) < 2, boxes[:3]
    assert hebrew_article.locator('[data-interlinear-flow="original"] .interlinear-original-rendering').first.get_attribute("dir") == "ltr"

    # Light and dark contrast for interlinear text, words, and guardrails.
    hebrew_article.locator('[data-testid="interlinear-order-translation"]').click()
    def contrast_report():
        return page.evaluate(
            """() => {
              const parse = (value) => {
                const match = value.match(/rgba?\\(([^)]+)\\)/);
                if (!match) return null;
                const parts = match[1].split(',').map((part) => parseFloat(part.trim()));
                return {r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1};
              };
              const composite = (fg, bg) => ({
                r: fg.r * fg.a + bg.r * (1 - fg.a),
                g: fg.g * fg.a + bg.g * (1 - fg.a),
                b: fg.b * fg.a + bg.b * (1 - fg.a),
                a: 1,
              });
              const effectiveBg = (el) => {
                let node = el;
                let stack = [];
                while (node && node.nodeType === 1) {
                  const bg = parse(getComputedStyle(node).backgroundColor);
                  if (bg && bg.a > 0) stack.push(bg);
                  if (bg && bg.a >= 1) break;
                  node = node.parentElement;
                }
                let result = {r: 255, g: 255, b: 255, a: 1};
                for (let i = stack.length - 1; i >= 0; i -= 1) result = composite(stack[i], result);
                return result;
              };
              const luminance = (c) => {
                const channel = (v) => {
                  const s = v / 255;
                  return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
                };
                return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b);
              };
              const ratio = (a, b) => {
                const l1 = luminance(a), l2 = luminance(b);
                return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
              };
              const article = document.querySelector('#lexicon-panel [data-interlinear-word-study]');
              const selectors = [
                '.interlinear-token-form',
                '.interlinear-word',
                '.interlinear-guardrail',
                '.interlinear-instructions',
                '[data-word-study-selected-detail]',
              ];
              return selectors.map((selector) => {
                const el = article.querySelector(selector);
                if (!el) return {selector, ratio: null};
                const fg = parse(getComputedStyle(el).color);
                const bg = effectiveBg(el);
                const blended = composite(fg, bg);
                return {selector, ratio: Number(ratio(blended, bg).toFixed(2))};
              });
            }"""
        )

    set_theme(page, "light")
    light = contrast_report()
    set_theme(page, "dark")
    dark = contrast_report()
    for report in (light, dark):
        for item in report:
            assert item["ratio"] is not None and item["ratio"] >= 4.5, (report, item)
    set_theme(page, "light")

    # Responsive viewport matrix: 320, 375, 390, 430, 768, 1440 px. Every width
    # must avoid horizontal scrolling and keep selected-word details reachable.
    for width in (320, 375, 390, 430, 768, 1440):
        set_viewport(page, width, 900, width < 768)
        open_home(page, public_app_base_url)
        select_passage(page, "Psalms", 23)
        _select_verse(page, 6)
        _open_word_study(page)
        panel = page.locator("#lexicon-panel")
        article = panel.locator("[data-interlinear-word-study]")
        expect(article).to_be_visible(timeout=30000)
        expect(article.locator("[data-interlinear-flow]")).to_be_visible()
        metrics = page.evaluate(
            "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
        )
        assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, (width, metrics)
        _token(article, 3).click()
        detail = article.locator("[data-word-study-selected-detail]")
        expect(detail).to_contain_text("H2617", timeout=30000)
        detail.scroll_into_view_if_needed()
        expect(detail).to_be_in_viewport()
        box = detail.bounding_box()
        assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1, (width, box)
        if width == 320:
            capture_screenshot(page, artifacts_dir / "lx7-mobile-320-hebrew-selected-details.png")
    set_viewport(page, 1440, 1000, False)


def test_lx7_mobile_greek_interlinear_and_selected_details_screenshots(
    page, public_app_base_url, artifacts_dir
):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    article = panel.locator("[data-interlinear-word-study]")
    expect(article).to_be_visible(timeout=30000)
    _token(article, 5).click()
    detail = _wait_complete_detail(article)
    expect(detail).to_contain_text("G3056")
    _scroll_to_verse_start(page)
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-greek-interlinear-light.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-greek-interlinear-dark.png")
    _scroll_selected_heading_center(page)
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-greek-selected-details-dark.png")
    set_theme(page, "light")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lx7-mobile-greek-selected-details-light.png")
