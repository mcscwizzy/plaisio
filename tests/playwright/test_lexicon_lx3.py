from __future__ import annotations

import json
import time

import pytest

from tests.playwright.support import (
    capture_screenshot,
    open_home,
    select_passage,
    set_viewport,
    wait_for_panel_animations_idle,
)


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]


def _select_verse(page, verse: int = 1) -> None:
    page.locator(
        f'#chapter-reader .reader-pane.is-active [data-verse="{verse}"] .verse-text'
    ).click()
    page.wait_for_function(
        "verse => window.BHFStudySelection?.getState?.().startVerse === verse",
        arg=verse,
    )


def _open_word_study_from_passage_action(page) -> None:
    button = page.locator('[data-passage-action="word_study"]')
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )


def _open_lexicon_search_from_word_study(page) -> None:
    button = page.locator('[data-testid="lexicon-show-search"]')
    expect(button).to_be_visible()
    button.click()
    expect(page.locator('[data-testid="lexicon-search-input"]')).to_be_visible()


def _search_lexicon(page, query: str, language: str = "all") -> None:
    page.locator('[data-testid="lexicon-language-filter"]').select_option(language)
    page.locator('[data-testid="lexicon-search-input"]').fill(query)
    page.locator('[data-testid="lexicon-search-button"]').click()


def test_word_study_discovers_from_reader_selection_and_opens_entry_and_concordance(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    _open_word_study_from_passage_action(page)

    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible()
    expect(panel.locator(".word-study-reader")).to_be_visible()
    # The English verse selection starts explicitly ambiguous; no token is
    # inferred from English word position.
    choices = panel.locator('[data-testid="word-study-token-choice"]')
    expect(choices.first).to_be_visible()
    assert choices.count() >= 5
    expect(panel.locator(".word-study-reader h3").filter(
        has_text="Multiple possible original-language words"
    ).first).to_be_visible()
    logos_choice = choices.filter(has_text="λόγος").first
    expect(logos_choice).to_contain_text("G3056")
    expect(logos_choice).to_contain_text("Verified lexical identity")
    logos_choice.click()

    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator(".word-study-fact").filter(has_text="Original Word")).to_contain_text(
        "λόγος"
    )
    expect(result.locator(".word-study-fact").filter(has_text="Strong's")).to_contain_text("G3056")
    expect(result.locator(".word-study-fact").filter(has_text="Language")).to_contain_text("Greek")
    expect(result.locator(".word-study-fact").filter(has_text="Morphology")).to_contain_text("noun")

    # Open the lexical entry from the Word Study result.
    result.locator('[data-testid="word-study-open-entry"]').click()
    entry_detail = panel.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry_detail).to_be_visible(timeout=30000)
    expect(entry_detail).to_contain_text("Greek lexical identity")
    expect(entry_detail).to_contain_text("λόγος")
    expect(entry_detail).to_contain_text("G3056")
    expect(entry_detail).to_contain_text("Source definition")
    expect(entry_detail).to_contain_text("Provenance and attribution")
    expect(entry_detail).to_contain_text("Open Scriptures")
    expect(entry_detail).to_contain_text("Attested word forms")
    expect(entry_detail).to_contain_text("Alternative lexical entries and homographs")
    expect(entry_detail).to_contain_text("Source gaps")
    expect(entry_detail).to_contain_text("No curated CKL word-study links are recorded")

    # Open the concordance from the entry.
    entry_detail.locator('[data-testid="lexicon-entry-concordance-button"]').click()
    concordance = panel.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    expect(concordance).to_contain_text("330 occurrences")
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("John")
    expect(concordance).to_contain_text("40 occurrences")
    concordance_list = concordance.locator("[data-lexicon-concordance-list]")
    expect(concordance_list).to_contain_text("John 1:1 · word 5")
    expect(concordance_list).to_contain_text("λόγος")
    expect(concordance_list).to_contain_text("G3056")
    expect(concordance_list).to_contain_text("Verified lexical identity")
    expect(concordance_list).to_contain_text("Maps to John 1:1")

    # Occurrence navigation opens the reader passage and identifies the token.
    occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="John 1:14 · word 3"
    ).first
    occurrence.click()
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 14"
    )
    assert page.evaluate("() => window.BHFStudySelection.getState().book") == "John"
    assert page.evaluate("() => window.BHFStudySelection.getState().chapter") == 1
    study_text = panel.locator("[data-deterministic-study-result]").inner_text()
    assert "λόγος" in study_text
    assert "G3056" in study_text

    # Browser Back restores the reader selection that existed before the
    # concordance occurrence navigation; Forward returns to the occurrence.
    page.go_back()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 1"
    )
    assert page.evaluate("() => window.BHFStudySelection.getState().book") == "John"
    page.go_forward()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 14"
    )


def test_lexicon_workspace_search_filters_entry_concordance_pagination_and_navigation(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study_from_passage_action(page)
    _open_lexicon_search_from_word_study(page)

    workspace = page.locator("[data-lexicon-workspace-root]")
    expect(workspace).to_be_visible()
    expect(workspace.locator("h2")).to_have_text("Lexicon")

    # Strong's search with leading zeros and lowercase normalizes.
    _search_lexicon(page, "h02617", "all")
    results = workspace.locator('[data-lexicon-result]')
    expect(results.first).to_be_visible(timeout=30000)
    assert results.count() == 1
    card_text = results.first.inner_text()
    for expected in [
        "Hebrew", "H2617", "חֶסֶד", "cheçed", "kindness", "Noun Masculine", "251", "Open Scriptures Hebrew Lexicon", "CC BY 4.0",
    ]:
        assert expected in card_text, expected
    expect(results.first.locator('[title="Source code: n-m"]').first).to_have_text(
        "Noun Masculine"
    )
    expect(workspace.locator("[data-lexicon-results-summary]")).to_contain_text("1 entry")

    # Open the entry detail view; primary identity and alternatives are separated.
    results.first.locator('[data-testid="lexicon-open-entry"]').click()
    entry_detail = workspace.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry_detail).to_be_visible(timeout=30000)
    entry_text = entry_detail.inner_text().lower()
    for expected in [
        "hebrew lexical identity",
        "חֶסֶד",
        "h2617",
        "source definition",
        "grammatical information",
        "noun masculine",
        "attested word forms",
        "concordance",
        "251 occurrences",
        "provenance and attribution",
        "homographs",
        "h2616",
        "h2618",
        "source gaps",
    ]:
        assert expected in entry_text, expected
    expect(entry_detail.locator('[title="Source code: n-m"]').first).to_have_text(
        "Noun Masculine"
    )

    # Browse concordance with filters and deterministic pagination.
    entry_detail.locator('[data-testid="lexicon-entry-concordance-button"]').click()
    concordance = workspace.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    expect(concordance).to_contain_text("251 occurrences")
    occurrences = concordance.locator('[data-testid="lexicon-occurrence"]')
    assert occurrences.count() == 25
    expect(concordance.locator("[data-lexicon-concordance-page-status]")).to_have_text("Page 1 of 11")

    concordance.locator("[data-lexicon-concordance-next]").click()
    expect(concordance.locator("[data-lexicon-concordance-page-status]")).to_have_text("Page 2 of 11")
    expect(concordance.locator('[data-testid="lexicon-occurrence"]').first).to_be_visible()
    concordance.locator("[data-lexicon-concordance-prev]").click()
    expect(concordance.locator("[data-lexicon-concordance-page-status]")).to_have_text("Page 1 of 11")

    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("Psalms")
    expect(concordance).to_contain_text("129 occurrences")
    expect(concordance.locator("[data-lexicon-concordance-page-status]")).to_have_text("Page 1 of 6")

    concordance.locator('[data-testid="lexicon-concordance-testament"]').select_option("new")
    expect(concordance.locator("[data-lexicon-concordance-list]")).to_contain_text(
        "No occurrences match these concordance filters"
    )
    concordance.locator('[data-testid="lexicon-concordance-testament"]').select_option("old")
    expect(concordance.locator('[data-testid="lexicon-concordance-book"]')).to_have_value("")
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("Psalms")
    expect(concordance).to_contain_text("129 occurrences")

    # Clicking the gold occurrence Psalm 23:6, word 3 navigates the reader to
    # that English reference and identifies the original-language token.
    target_occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="Psalms 23:6 · word 3"
    ).first
    expect(target_occurrence).to_contain_text("Maps to Psalms 23:6")
    target_occurrence.click()
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 6"
    )
    selection = page.evaluate("() => window.BHFStudySelection.getState()")
    assert selection["book"] == "Psalms"
    assert selection["chapter"] == 23
    study_text = page.locator("#lexicon-panel [data-deterministic-study-result]").inner_text()
    assert "H2617" in study_text
    assert "חֶסֶד" in study_text or "חֶ֣סֶד" in study_text


def test_lexicon_search_states_invalid_empty_rapid_and_stale_responses(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study_from_passage_action(page)
    _open_lexicon_search_from_word_study(page)
    workspace = page.locator("[data-lexicon-workspace-root]")

    # Numeric-only Strong's query without language stays explicitly ambiguous.
    _search_lexicon(page, "02617", "all")
    error = workspace.locator("[data-lexicon-error]")
    expect(error).to_be_visible()
    expect(error).to_contain_text("ambiguous")
    expect(error).to_contain_text("language")

    # With a language filter it resolves.
    page.locator('[data-testid="lexicon-language-filter"]').select_option("hebrew")
    page.locator('[data-testid="lexicon-search-button"]').click()
    expect(error).to_be_hidden()
    expect(workspace.locator('[data-lexicon-result]').first).to_contain_text("H2617")

    # Language mismatch is explicit.
    _search_lexicon(page, "H2617", "greek")
    expect(error).to_be_visible()
    expect(error).to_contain_text("greek language filter")

    # No results state.
    _search_lexicon(page, "zzzz-not-a-lexical-entry", "all")
    expect(workspace.locator("[data-lexicon-results-region]")).to_contain_text("No lexical entries matched")

    # Rapid searches: cancel or ignore stale responses.
    page.route("**/api/lexicon/search*", _delay_first_search)
    try:
        page.locator('[data-testid="lexicon-language-filter"]').select_option("all")
        page.locator('[data-testid="lexicon-search-input"]').fill("H2617")
        page.locator('[data-testid="lexicon-search-button"]').click()
        page.locator('[data-testid="lexicon-search-input"]').fill("G3056")
        page.locator('[data-testid="lexicon-search-button"]').click()
        expect(workspace.locator("[data-lexicon-results-summary]")).to_contain_text("G3056", timeout=30000)
        workspace.wait_for_function(
            """
            () => {
              const summary = document.querySelector('[data-lexicon-results-summary]')?.textContent || '';
              return summary.includes('G3056') && !summary.includes('H2617');
            }
            """,
            timeout=30000,
        )
        expect(workspace.locator('[data-lexicon-result]').first).to_contain_text("λόγος")
    finally:
        page.unroute("**/api/lexicon/search*", _delay_first_search)


def _delay_first_search(route):
    url = route.request.url
    if "q=H2617" in url:
        time.sleep(0.6)
    route.continue_()


def test_english_psalm_51_merged_mapping_is_explicit_and_token_is_selectable(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 51)
    _select_verse(page, 1)
    _open_word_study_from_passage_action(page)

    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible()
    expect(panel.locator(".word-study-order-note")).to_contain_text(
        "PLAISIO does not infer a token from English word position"
    )
    choices = panel.locator('[data-testid="word-study-token-choice"]')
    expect(choices.first).to_be_visible()
    all_choices = choices.all_inner_texts()
    joined = "\n".join(all_choices)
    assert "H2603" in joined
    assert "Psalms 51:3" in joined
    # Select the specific original-language token H2603 rather than an English
    # word position.
    h2603_choice = choices.filter(has_text="H2603").first
    expect(h2603_choice).to_contain_text("חָנֵּ")
    expect(h2603_choice).to_contain_text("Verified lexical identity")
    h2603_choice.click()
    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator(".word-study-fact").filter(has_text="Original Word")).to_contain_text("חָנֵּ")
    expect(result.locator(".word-study-fact").filter(has_text="Strong's")).to_contain_text("H2603")
    expect(result.locator(".word-study-fact").filter(has_text="Language")).to_contain_text("Hebrew")
    assert page.evaluate("() => window.BHFStudySelection.getState().book") == "Psalms"
    assert page.evaluate("() => window.BHFStudySelection.getState().chapter") == 51


def test_split_and_token_only_concordance_occurrences_require_manual_navigation(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study_from_passage_action(page)
    _open_lexicon_search_from_word_study(page)
    workspace = page.locator("[data-lexicon-workspace-root]")

    # Split mapping: Psalms 13:6 maps to two English verses; never navigate
    # silently. The reader stays at the previous selection until the user chooses.
    _search_lexicon(page, "H589", "hebrew")
    workspace.locator('[data-lexicon-result]').first.locator(
        '[data-testid="lexicon-open-concordance"]'
    ).click()
    concordance = workspace.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("Psalms")
    split_occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="Psalms 13:6 · word 1"
    ).first
    expect(split_occurrence).to_contain_text("Split mapping — choose manually")
    split_occurrence.click()
    notice = workspace.locator("[data-lexicon-navigation-notice]")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("more than one English verse")
    selection = page.evaluate("() => window.BHFStudySelection.getState()")
    assert selection["book"] == "Psalms"
    assert selection["chapter"] == 23
    assert selection["startVerse"] == 6
    expect(notice.get_by_role("button", name="Go to Psalms 13:5")).to_be_visible()
    expect(notice.get_by_role("button", name="Go to Psalms 13:6")).to_be_visible()
    notice.get_by_role("button", name="Go to Psalms 13:5").click()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 5"
    )
    assert page.evaluate("() => window.BHFStudySelection.getState().chapter") == 13
    expect(notice).to_contain_text("Moved the reader to Psalms 13:5")
    notice.get_by_role("button", name="Open original-language token in Word Study").click()
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )
    study_text = page.locator("#lexicon-panel [data-deterministic-study-result]").inner_text()
    assert "H589" in study_text

    # Token-only reference: 1 Kings 18:33 has no English verse. The UI must not
    # offer a bogus 1 Kings 0:0 navigation target.
    _open_lexicon_search_from_word_study(page)
    _search_lexicon(page, "H6186", "hebrew")
    workspace.locator('[data-lexicon-result]').first.locator(
        '[data-testid="lexicon-open-concordance"]'
    ).click()
    expect(concordance).to_be_visible(timeout=30000)
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("1 Kings")
    token_only_occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="1 Kings 18:33 · word 1"
    ).first
    expect(token_only_occurrence).to_contain_text("Token-only reference")
    token_only_occurrence.click()
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("token-only reference with no matching English verse")
    assert notice.get_by_role("button", name="1 Kings 0:0").count() == 0
    expect(
        notice.get_by_role("button", name="Open original-language token in Word Study")
    ).to_be_visible()
    expect(
        notice.get_by_role("button", name="Choose a token from this original-language verse")
    ).to_be_visible()


def test_explore_word_study_entry_point_opens_lexicon_without_selection(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    page.locator('[data-testid="app-dock-explore"]').click()
    page.wait_for_function(
        "() => window.BHFStudyCompanion?.getState?.().mode === 'explore'"
    )
    word_study_row = page.locator("[data-companion-deeper]").get_by_role(
        "button", name="Word Study"
    ).first
    expect(word_study_row).to_be_visible()
    word_study_row.click()
    workspace = page.locator("[data-lexicon-workspace-root]")
    expect(workspace).to_be_visible(timeout=30000)
    expect(page.locator('[data-testid="lexicon-search-input"]')).to_be_visible()


def test_mobile_lexicon_workspace_and_word_study_are_usable(
    page, public_app_base_url, artifacts_dir
):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    select_passage(page, "John", 3)
    _select_verse(page, 16)
    wait_for_panel_animations_idle(page)
    # Compact companion opens as a sheet; expand to full and open Word Study.
    study_control = page.locator('[data-companion-state-control="study"]')
    if study_control.is_visible():
        study_control.click()
        wait_for_panel_animations_idle(page)
    word_study = page.locator('[data-companion-resource="word_study"]').first
    expect(word_study).to_be_visible()
    word_study.click()
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )
    _open_lexicon_search_from_word_study(page)
    workspace = page.locator("[data-lexicon-workspace-root]")
    expect(workspace).to_be_visible()
    _search_lexicon(page, "G2316", "all")
    result = workspace.locator('[data-lexicon-result]').first
    expect(result).to_be_visible(timeout=30000)
    expect(result).to_contain_text("θεός")
    result.locator('[data-testid="lexicon-open-entry"]').click()
    entry_detail = workspace.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry_detail).to_be_visible(timeout=30000)
    expect(entry_detail).to_contain_text("G2316")
    # Measure that the mobile search UI does not overflow horizontally.
    metrics = page.evaluate(
        """
        () => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
          inputVisible: Boolean(document.querySelector('[data-testid="lexicon-search-input"]')?.getClientRects().length),
        })
        """
    )
    assert metrics["inputVisible"] is True
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics


def test_translation_switching_keeps_lexicon_identity_independent_and_private(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    requests = []
    page.on("request", lambda request: requests.append(request))
    _open_word_study_from_passage_action(page)
    panel = page.locator("#lexicon-panel")
    logos_choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
        has_text="λόγος"
    ).first
    expect(logos_choice).to_be_visible()
    logos_choice.click()
    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator(".word-study-fact").filter(has_text="Strong's")).to_contain_text("G3056")
    first_translation = page.locator('[data-testid="translation-select"]').input_value()

    # Switch translation; the original-language lexical identity is unchanged.
    other = "kjv" if first_translation != "kjv" else "asv"
    page.locator('[data-testid="translation-select"]').select_option(other)
    page.wait_for_function(
        "translation => window.BHFStudySelection?.getState?.().translation === translation",
        arg=other,
    )
    _open_lexicon_search_from_word_study(page)
    _search_lexicon(page, "G3056", "all")
    result_card = page.locator('[data-lexicon-result]').first
    expect(result_card).to_be_visible(timeout=30000)
    expect(result_card).to_contain_text("λόγος")
    expect(result_card).to_contain_text("G3056")
    expect(result_card).to_contain_text("Greek")

    # Lexicon calls are bounded GET requests with no translation text bodies.
    lexicon_requests = [r for r in requests if "/api/lexicon/" in r.url]
    assert lexicon_requests
    assert all(r.method == "GET" for r in lexicon_requests)
    assert all(not (r.post_data or "") for r in lexicon_requests)
    # Translation selection and lexicon requests never include private local
    # XML payload keys.
    for request in requests:
        body = request.post_data or ""
        assert "translation_xml" not in body
        assert "<xml" not in body.lower()
        assert "device_local" not in body


def _import_manual_device_translation(page, name: str, xml: str) -> None:
    page.locator('[data-testid="translation-import-button"]').click()
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    dialog.locator("[data-translation-import-tab='manual']").click()
    expect(dialog.locator("[data-translation-import-manual]")).to_be_visible()
    dialog.locator("[data-translation-import-name]").fill(name)
    dialog.locator("[data-translation-import-file]").set_input_files(
        {
            "name": "device-local-lx3-test.xml",
            "mimeType": "application/xml",
            "buffer": xml.encode("utf-8"),
        }
    )
    dialog.locator("[data-translation-import-confirm]").check()
    dialog.locator("[data-translation-import-manual] button[type='submit']").click()
    expect(dialog).to_be_hidden()


def test_word_study_and_concordance_with_device_local_imported_translation(
    page, public_app_base_url
):
    marker_john_1 = "DEVICE-LOCAL-PRIVATE-JOHN-1-1"
    marker_john_14 = "DEVICE-LOCAL-PRIVATE-JOHN-1-14"
    marker_psalm_23 = "DEVICE-LOCAL-PRIVATE-PSALMS-23-6"
    manual_xml = f"""
    <XMLBIBLE biblename="Device Local LX3 Test" language="en">
      <BIBLEBOOK bnumber="43" bname="John">
        <CHAPTER cnumber="1">
          <VERS vnumber="1">{marker_john_1}</VERS>
          <VERS vnumber="14">{marker_john_14}</VERS>
        </CHAPTER>
      </BIBLEBOOK>
      <BIBLEBOOK bnumber="19" bname="Psalms">
        <CHAPTER cnumber="23">
          <VERS vnumber="6">{marker_psalm_23}</VERS>
        </CHAPTER>
      </BIBLEBOOK>
    </XMLBIBLE>
    """.strip()
    requests = []
    page.on("request", lambda request: requests.append(request))

    open_home(page, public_app_base_url)
    _import_manual_device_translation(page, "Device Local LX3 Test", manual_xml)
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=marker_john_1,
    )
    expect(page.locator('[data-testid="translation-select"]')).to_have_value(
        "device-local-lx3-test"
    )

    # The reader selection comes from the device-local imported translation.
    # Word Study must remain usable while keeping the selected English text,
    # the XML payload, and local-only fields off the network.
    _select_verse(page, 1)
    _open_word_study_from_passage_action(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible()
    expect(panel.locator(".word-study-reader")).to_be_visible()
    expect(
        panel.locator(".word-study-reader h3").filter(
            has_text="Multiple possible original-language words"
        ).first
    ).to_be_visible()
    choices = panel.locator('[data-testid="word-study-token-choice"]')
    logos_choice = choices.filter(has_text="λόγος").first
    expect(logos_choice).to_be_visible()
    expect(logos_choice).to_contain_text("G3056")
    logos_choice.click()
    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator(".word-study-fact").filter(has_text="Strong's")).to_contain_text(
        "G3056"
    )
    # The interlinear renders the local translation wording on this device; the
    # private marker must never appear in a network request body or URL. Hyphens
    # are separate translation punctuation tokens in the interlinear flow.
    assert all(part in panel.inner_text() for part in marker_john_1.split("-"))

    study_bodies = [
        json.loads(request.post_data or "{}")
        for request in requests
        if "/api/study/actions" in request.url and request.method == "POST"
    ]
    assert len(study_bodies) == 1, study_bodies
    detail_body = study_bodies[0]
    assert detail_body.get("action") == "word_study"
    assert detail_body.get("original_language") is True
    assert detail_body.get("token_book") == "John"
    assert detail_body.get("token_chapter") == 1
    assert detail_body.get("token_verse") == 1
    assert detail_body.get("selected_text") == ""
    assert detail_body.get("surface_form") == ""
    assert detail_body.get("lemma") == ""
    assert detail_body.get("query") == ""

    # Concordance remains available and navigates the reader in the same
    # device-local translation without uploading its text.
    result.locator('[data-testid="word-study-open-concordance"]').click()
    concordance = panel.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("John")
    expect(concordance.locator("[data-lexicon-concordance-list]")).to_contain_text(
        "John 1:14 · word 3"
    )
    occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="John 1:14 · word 3"
    ).first
    occurrence.click()
    expect(panel.locator("[data-deterministic-study-result]")).to_be_visible(timeout=30000)
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 14"
    )
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=marker_john_14,
    )
    expect(page.locator('[data-testid="translation-select"]')).to_have_value(
        "device-local-lx3-test"
    )
    assert marker_john_14 in page.locator("#chapter-reader").inner_text()
    expect(panel.locator("[data-deterministic-study-result]")).to_contain_text("G3056")

    for request in requests:
        url = request.url
        body = request.post_data or ""
        for marker in (marker_john_1, marker_john_14, marker_psalm_23):
            assert marker not in url
            assert marker not in body
        assert "<xml" not in body.lower()
        assert "device_local" not in body


def _synthetic_github_bible_xml(john_1_marker: str, john_14_marker: str) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<bible translation="English BSB (synthetic LX3 test fixture)" status="Test fixture; Public Domain">',
        '<testament name="Old">',
    ]
    for book in range(1, 67):
        parts.append(f'<book number="{book}"><chapter number="1">')
        for verse in range(1, 471):
            if book == 43 and verse == 1:
                text = john_1_marker
            elif book == 43 and verse == 14:
                text = john_14_marker
            else:
                text = "Synthetic test text."
            parts.append(f'<verse number="{verse}">{text}</verse>')
        parts.append("</chapter></book>")
    parts.append("</testament></bible>")
    return "".join(parts)


def test_word_study_and_concordance_with_github_imported_translation(
    page, public_app_base_url
):
    marker_john_1 = "GITHUB-IMPORTED-PRIVATE-JOHN-1-1"
    marker_john_14 = "GITHUB-IMPORTED-PRIVATE-JOHN-1-14"
    download_body = _synthetic_github_bible_xml(marker_john_1, marker_john_14)

    def handle_download(route):
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Access-Control-Allow-Origin": "*",
            },
            body=download_body,
        )

    requests = []
    page.on("request", lambda request: requests.append(request))
    page.route(
        "https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/**",
        handle_download,
    )
    open_home(page, public_app_base_url)
    page.locator('[data-testid="translation-import-button"]').click()
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    page.wait_for_function(
        "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
    )
    dialog.locator('button[data-github-translation-import="bsb"]').click()
    consent = dialog.locator("[data-github-import-consent]")
    expect(consent).to_be_visible()
    consent.locator("[data-github-import-confirm]").check()
    consent.locator("[data-github-import-confirm-continue]").click()
    expect(consent).to_be_hidden()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=marker_john_1,
    )
    expect(page.locator('[data-testid="translation-select"]')).to_have_value("bsb")

    _select_verse(page, 1)
    _open_word_study_from_passage_action(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible()
    logos_choice = (
        panel.locator('[data-testid="word-study-token-choice"]')
        .filter(has_text="λόγος")
        .first
    )
    expect(logos_choice).to_be_visible()
    logos_choice.click()
    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator(".word-study-fact").filter(has_text="Strong's")).to_contain_text(
        "G3056"
    )
    assert all(part in panel.inner_text() for part in marker_john_1.split("-"))

    result.locator('[data-testid="word-study-open-concordance"]').click()
    concordance = panel.locator("[data-lexicon-concordance-region]")
    expect(concordance).to_be_visible(timeout=30000)
    concordance.locator('[data-testid="lexicon-concordance-book"]').select_option("John")
    occurrence = concordance.locator('[data-testid="lexicon-occurrence"]').filter(
        has_text="John 1:14 · word 3"
    ).first
    occurrence.click()
    expect(panel.locator("[data-deterministic-study-result]")).to_be_visible(timeout=30000)
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 14"
    )
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=marker_john_14,
    )
    expect(page.locator('[data-testid="translation-select"]')).to_have_value("bsb")
    assert marker_john_14 in page.locator("#chapter-reader").inner_text()

    for request in requests:
        url = request.url
        body = request.post_data or ""
        for marker in (marker_john_1, marker_john_14):
            assert marker not in url
            assert marker not in body
        assert "<xml" not in body.lower()
        assert "device_local" not in body


def test_offline_lexicon_state_is_explicit(page, public_app_base_url):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study_from_passage_action(page)
    _open_lexicon_search_from_word_study(page)
    page.evaluate("() => { Object.defineProperty(navigator, 'onLine', {value: false, configurable: true}); }")
    _search_lexicon(page, "H2617", "all")
    error = page.locator("[data-lexicon-error]")
    expect(error).to_be_visible()
    expect(error).to_contain_text("not available offline")
    expect(page.locator("[data-lexicon-status]")).to_contain_text("Offline")
    page.evaluate("() => { Object.defineProperty(navigator, 'onLine', {value: true, configurable: true}); }")
    page.locator('[data-testid="lexicon-search-button"]').click()
    expect(page.locator('[data-lexicon-result]').first).to_be_visible(timeout=30000)
