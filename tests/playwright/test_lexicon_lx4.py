from __future__ import annotations

import json
import re
from urllib.parse import urlparse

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

SENTINEL_TRANSLATION_TEXT = "PRIVATE-SENTINEL-LX4-TRANSLATION-9f4c"
SENTINEL_SELECTED_PHRASE = "Word was with God"

GITHUB_RAW_PATTERN = "https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/**"
GITHUB_REVISION = "61622da8959f66266a977e50effd9534e9093384"


def _github_pinned_url(filename: str) -> str:
    return f"https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/{GITHUB_REVISION}/{filename}"


def _github_alignment_xml(sentinel: str) -> str:
    """66-book synthetic XML that satisfies the BSB catalog size checks."""
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<bible translation="Synthetic GitHub Alignment Test" status="Public Domain test fixture">',
        '<testament name="Old">',
    ]
    for book in range(1, 67):
        parts.append(f'<book number="{book}">')
        parts.append('<chapter number="1">')
        for verse in range(1, 471):
            if book == 1 and verse == 1:
                text = (
                    "In the beginning God created the heaven and the earth. "
                    + sentinel
                )
            elif book == 43 and verse == 1:
                text = (
                    "In the beginning was the Word, and the Word was with God, "
                    "and the Word was God."
                )
            else:
                text = "Synthetic test text."
            parts.append(f'<verse number="{verse}">{text}</verse>')
        parts.append("</chapter>")
        parts.append("</book>")
    parts.append("</testament>")
    parts.append("</bible>")
    return "".join(parts)


def _select_text_in_active_verse(page, phrase: str, verse: int = 1) -> None:
    page.wait_for_function(
        """({phrase, verse}) => {
          const root = document.querySelector(
            `#chapter-reader .reader-pane.is-active [data-verse="${verse}"] .verse-text`
          ) || document.querySelector(`#chapter-reader [data-verse="${verse}"] .verse-text`);
          return Boolean(root && (root.textContent || "").includes(phrase));
        }""",
        arg={"phrase": phrase, "verse": verse},
    )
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


def _open_word_study(page) -> None:
    button = page.locator('[data-passage-action="word_study"]')
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.click()


def _import_manual_device_translation(page, name: str, xml: str) -> None:
    button = page.locator('[data-testid="translation-import-button"]')
    if button.is_visible():
        button.click()
    else:
        page.evaluate(
            "() => document.querySelector('[data-testid=\"translation-import-button\"]')?.click()"
        )
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    dialog.locator("[data-translation-import-tab='manual']").click()
    expect(dialog.locator("[data-translation-import-manual]")).to_be_visible()
    dialog.locator("[data-translation-import-name]").fill(name)
    dialog.locator("[data-translation-import-file]").set_input_files(
        {
            "name": "device-local-lx4-test.xml",
            "mimeType": "application/xml",
            "buffer": xml.encode("utf-8"),
        }
    )
    dialog.locator("[data-translation-import-confirm]").check()
    dialog.locator("[data-translation-import-manual] button[type='submit']").click()
    expect(dialog).to_be_hidden()


def _import_github_bsb(page, xml: str) -> None:
    button = page.locator('[data-testid="translation-import-button"]')
    if button.is_visible():
        button.click()
    else:
        page.evaluate(
            "() => document.querySelector('[data-testid=\"translation-import-button\"]')?.click()"
        )
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    page.wait_for_function(
        "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
    )
    entry = page.locator('[data-github-translation-id="bsb"]')
    entry.locator('button[data-github-translation-import="bsb"]').click()
    consent = dialog.locator("[data-github-import-consent]")
    expect(consent).to_be_visible()
    consent.locator("[data-github-import-confirm]").check()
    consent.locator("[data-github-import-confirm-continue]").click()
    expect(consent).to_be_hidden()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    dialog.locator("[data-close-translation-import]").first.click()
    expect(dialog).to_be_hidden()


def _request_dump(request) -> str:
    headers = "\n".join(f"{key}: {value}" for key, value in request.headers.items())
    return f"{request.method} {request.url}\n{headers}\n{request.post_data or ''}"


def test_desktop_reader_selection_aligns_genesis_1_1_and_opens_lx3_actions(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "Genesis", 1)
    _select_text_in_active_verse(page, "created", verse=1)
    _open_word_study(page)

    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-status-label]")).to_contain_text("Possible match")
    expect(result).to_contain_text("not verified scholarly alignments")
    expect(result.locator("[data-alignment-candidate]").first).to_contain_text("H1254")
    candidate = result.locator('[data-alignment-candidate][data-alignment-rank="1"]')
    expect(candidate).to_contain_text("בָּרָ֣א")
    expect(candidate).to_contain_text("verb, qal, perfect")
    expect(candidate).to_contain_text("create")
    expect(candidate).to_contain_text("Mapping evidence")
    expect(candidate).to_contain_text("Source rendering")

    # No token is silently selected: confirmation is required first.
    expect(result.locator('[data-testid="alignment-confirmed"]')).to_have_count(0)
    candidate.locator('[data-testid="alignment-confirm"]').click()
    confirmed = panel.locator('[data-testid="alignment-confirmed"]')
    expect(confirmed).to_be_visible()
    expect(confirmed).to_contain_text("User-confirmed association")
    expect(confirmed).to_contain_text("not a verified edition-specific mapping")
    expect(confirmed).to_contain_text("H1254")

    # Confirmed token opens LX3 lexical entry and concordance.
    confirmed.locator('[data-testid="alignment-open-entry"]').first.click()
    entry = panel.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry).to_be_visible(timeout=30000)
    expect(entry).to_contain_text("H1254")
    expect(entry).to_contain_text("Hebrew lexical identity")
    expect(entry).to_contain_text("Open Scriptures Hebrew Lexicon")

    # Re-select a multiword phrase and verify the composite candidate.
    expected_verse = page.locator('#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text')
    expected_verse.click()
    _select_text_in_active_verse(page, "In the beginning", verse=1)
    _open_word_study(page)
    phrase_result = panel.locator("[data-alignment-result]")
    expect(phrase_result).to_be_visible(timeout=30000)
    first_candidate = phrase_result.locator('[data-alignment-candidate][data-alignment-rank="1"]')
    expect(first_candidate).to_contain_text("H7225")
    expect(first_candidate).to_contain_text("In the beginning")
    expect(first_candidate).to_contain_text("Multiword rendering")

    # Switching translation preserves reader selection behavior and alignment.
    page.locator('[data-testid="translation-select"]').select_option("asv")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().translation === 'asv'"
    )
    select_passage(page, "Psalms", 23)
    _select_text_in_active_verse(page, "lovingkindness", verse=6)
    _open_word_study(page)
    psalm_result = panel.locator("[data-alignment-result]")
    expect(psalm_result).to_be_visible(timeout=30000)
    expect(psalm_result.locator('[data-alignment-candidate][data-alignment-rank="1"]')).to_contain_text(
        "H2617"
    )
    expect(psalm_result).to_contain_text("lovingkindness")


def test_reader_selection_keeps_ambiguous_john_1_1_candidates_unselected(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_text_in_active_verse(page, "Word", verse=1)
    _open_word_study(page)

    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-status-label]")).to_contain_text("Ambiguous match")
    expect(result).to_contain_text("does not select one silently")
    candidates = result.locator("[data-alignment-candidate]")
    assert candidates.count() >= 3
    logos_positions = []
    for index in range(candidates.count()):
        card = candidates.nth(index)
        if "G3056" in card.inner_text():
            logos_positions.append(card.inner_text())
    assert len(logos_positions) >= 3
    # Expanded prefix-article candidates remain distinct from single-token choices.
    expect(result.locator("[data-alignment-manual-tokens]")).to_be_attached()
    expect(result.locator('[data-testid="alignment-confirmed"]')).to_have_count(0)
    capture_screenshot(page, artifacts_dir / "lexicon-lx4-desktop-light.png")

    # Manual token selection also requires an explicit user click.
    manual = result.locator("[data-alignment-manual-tokens]")
    manual.locator(":scope > summary").click()
    logos_manual_card = manual.locator('[data-alignment-token-strongs="G3056"]').first
    logos_manual_card.locator('xpath=ancestor::li').locator('[data-testid="alignment-manual-token"]').click()
    confirmed = panel.locator('[data-testid="alignment-confirmed"]')
    expect(confirmed).to_be_visible()
    expect(confirmed).to_contain_text("User-confirmed association")
    expect(confirmed).to_contain_text("λόγος")

    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lexicon-lx4-desktop-dark.png")


def test_mobile_reader_alignment_screenshot_dark(page, public_app_base_url, artifacts_dir):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    set_theme(page, "dark")
    select_passage(page, "John", 1)
    _select_text_in_active_verse(page, "Word", verse=1)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-status-label]")).to_contain_text("Ambiguous match")
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    capture_screenshot(page, artifacts_dir / "lexicon-lx4-mobile-dark.png")


def test_private_translation_alignment_and_comparison_keep_sentinels_client_side(
    page, public_app_base_url, artifacts_dir
):
    private_xml = f"""
    <XMLBIBLE biblename="Device Local LX4 Test" language="en">
      <BIBLEBOOK bnumber="43" bname="John">
        <CHAPTER cnumber="1">
          <VERS vnumber="1">In the beginning was the Word, and the Word was with God, and the Word was God. {SENTINEL_TRANSLATION_TEXT}</VERS>
        </CHAPTER>
      </BIBLEBOOK>
      <BIBLEBOOK bnumber="19" bname="Psalms">
        <CHAPTER cnumber="23">
          <VERS vnumber="6">Surely goodness and lovingkindness shall follow me. {SENTINEL_TRANSLATION_TEXT}</VERS>
        </CHAPTER>
      </BIBLEBOOK>
    </XMLBIBLE>
    """.strip()
    requests = []
    page.on("request", lambda request: requests.append(request))

    open_home(page, public_app_base_url)
    _import_manual_device_translation(page, "Device Local LX4 Test", private_xml)
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=SENTINEL_TRANSLATION_TEXT,
    )
    expect(page.locator('[data-testid="translation-select"]')).to_have_value(
        "device-local-lx4-test"
    )
    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "device-local-lx4-test");
          const payload = record?.payload || {};
          return {
            installation: payload.installation || {},
            translation: payload.dataset?.translation || {},
          };
        }
        """
    )
    assert stored["installation"]["versification_status"] == "unverified"
    assert stored["translation"]["versification_status"] == "unverified"
    assert "assumed to map directly" in stored["installation"]["versification_note"]
    select_passage(page, "John", 1)
    _select_text_in_active_verse(page, SENTINEL_SELECTED_PHRASE, verse=1)
    _open_word_study(page)

    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-candidate]").first).to_contain_text("G3056")
    expect(result).to_contain_text("Client-side alignment")
    expect(result).to_contain_text("Word was with God")
    assumption = result.locator("[data-alignment-versification-assumption]")
    expect(assumption).to_be_visible()
    expect(assumption).to_contain_text("Versification has not been verified")
    expect(assumption).to_contain_text("assumes that its book order and verse numbers map directly")
    expect(assumption).to_contain_text("not a verified edition mapping")
    expect(result.locator("[data-alignment-unknown-words]")).to_contain_text(
        "does not treat them as verified supplied words"
    )
    expect(result.locator("[data-alignment-omitted]")).to_have_count(0)

    # All matching happened locally. Every lexicon request is a reference-only
    # GET; no privately imported text or selected phrase appears in any URL,
    # request body, or request header.
    study_posts = [
        request for request in requests if "/api/study/actions" in request.url and request.method == "POST"
    ]
    assert study_posts == []
    token_requests = [request for request in requests if "/api/lexicon/verse-tokens" in request.url]
    assert token_requests
    for request in token_requests:
        assert request.method == "GET"
        assert not (request.post_data or "")
        parsed = urlparse(request.url)
        assert set(parsed.query.split("&")) == {
            "book=John",
            "chapter=1",
            "verse=1",
        } or {"book=John", "chapter=1", "verse=1"}.issubset(set(parsed.query.split("&")))
    for request in requests:
        dump = _request_dump(request)
        assert SENTINEL_TRANSLATION_TEXT not in dump
        assert SENTINEL_SELECTED_PHRASE not in dump
        assert "<XMLBIBLE" not in dump
        assert "translation_xml" not in dump

    # Compare Translations also aligns client-side and includes the
    # original-language token alongside every installed translation.
    page.evaluate("() => window.BHFStudyCompanion.openResource('translation_comparison')")
    comparison = page.locator(".translation-comparison")
    expect(comparison).to_be_visible(timeout=30000)
    alignment_section = comparison.locator('[data-comparison-alignment="true"]')
    expect(alignment_section).to_be_visible(timeout=30000)
    expect(alignment_section).to_contain_text("Original-language tokens across translations")
    table = alignment_section.locator('[data-comparison-alignment-verse="1"]')
    expect(table).to_be_visible()
    expect(table).to_contain_text("λόγος")
    expect(table).to_contain_text("G3056")
    expect(table).to_contain_text("Ambiguous match")
    assert table.locator('td[data-comparison-alignment-state]').count() > 3
    assert alignment_section.locator('[data-comparison-alignment-state="ambiguous_match"]').count() >= 1
    assert "not verified edition-specific mappings" in alignment_section.inner_text()
    comparison_assumption = alignment_section.locator(
        '[data-comparison-versification-assumption="device-local-lx4-test"]'
    )
    expect(comparison_assumption).to_be_visible()
    expect(comparison_assumption).to_contain_text("Versification has not been verified")
    expect(comparison_assumption).to_contain_text(
        "assumes that its book order and verse numbers map directly"
    )

    for request in requests:
        dump = _request_dump(request)
        assert SENTINEL_TRANSLATION_TEXT not in dump
        assert SENTINEL_SELECTED_PHRASE not in dump
        if "/api/lexicon/verse-tokens" in request.url:
            parsed = urlparse(request.url)
            params = dict(part.split("=", 1) for part in parsed.query.split("&") if "=" in part)
            assert set(params) == {"book", "chapter", "verse"}, request.url
            assert params["book"] == "John"
            assert params["chapter"] == "1"
            assert params["verse"] == "1"
        if "/api/study/actions" in request.url and request.method == "POST":
            raise AssertionError("private alignment must not call the deterministic study endpoint")
    capture_screenshot(page, artifacts_dir / "lexicon-lx4-comparison-desktop.png")


def test_alignment_unavailable_state_is_explicit_when_tokens_cannot_load(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "Genesis", 1)
    page.route(
        re.compile(r".*/api/lexicon/verse-tokens.*"),
        lambda route: route.fulfill(
            status=503,
            content_type="application/json",
            body=json.dumps({"error": "Original-language data unavailable for this test."}),
        ),
    )
    try:
        _select_text_in_active_verse(page, "created", verse=1)
        _open_word_study(page)
        unavailable = page.locator('[data-testid="alignment-unavailable"]')
        expect(unavailable).to_be_visible(timeout=30000)
        expect(unavailable).to_contain_text("Original-language data unavailable")
        expect(unavailable).to_contain_text("offline lexicon")
        expect(unavailable).to_contain_text("not sent to the server")
    finally:
        page.unroute(re.compile(r".*/api/lexicon/verse-tokens.*"))


def test_verse_tokens_response_is_bounded_and_reference_only(page, public_app_base_url):
    open_home(page, public_app_base_url)
    payload = page.evaluate(
        """
        async () => {
          const response = await fetch('/api/lexicon/verse-tokens?book=John&chapter=3&verse=16');
          return {status: response.status, body: await response.json()};
        }
        """
    )
    assert payload["status"] == 200
    body = payload["body"]
    assert body["reference"] == "John 3:16"
    assert body["token_count"] <= body["bounded"]["max_tokens"] <= 200
    serialized = json.dumps(body)
    for forbidden in ("translation_text", "selected_text", "selected_word", "translation_xml"):
        assert forbidden not in serialized
    assert body["alignment"]["verified_edition_mappings"] == []


def test_mobile_manual_import_alignment_comparison_and_privacy(
    page, public_app_base_url, artifacts_dir
):
    mobile_xml = f"""
    <XMLBIBLE biblename="Device Local Mobile LX4" language="en">
      <BIBLEBOOK bnumber="43" bname="John">
        <CHAPTER cnumber="1">
          <VERS vnumber="1">In the beginning was the Word, and the Word was with God, and the Word was God. sanctuary {SENTINEL_TRANSLATION_TEXT}</VERS>
        </CHAPTER>
      </BIBLEBOOK>
    </XMLBIBLE>
    """.strip()
    set_viewport(page, 390, 844, True)
    requests = []
    page.on("request", lambda request: requests.append(request))
    open_home(page, public_app_base_url)
    _import_manual_device_translation(page, "Device Local Mobile LX4", mobile_xml)
    expect(page.locator('[data-testid="translation-select"]')).to_have_value(
        "device-local-mobile-lx4"
    )
    select_passage(page, "John", 1)
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=SENTINEL_TRANSLATION_TEXT,
    )
    _select_text_in_active_verse(page, SENTINEL_SELECTED_PHRASE, verse=1)
    _open_word_study(page)

    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-candidate]").first).to_contain_text("G3056")
    expect(result.locator("[data-alignment-versification-assumption]")).to_contain_text(
        "Versification has not been verified"
    )
    expect(result.locator("[data-alignment-versification-assumption]")).to_contain_text(
        "assumes that its book order and verse numbers map directly"
    )
    expect(result.locator("[data-alignment-unknown-words]")).to_contain_text(
        "sanctuary"
    )
    expect(result.locator("[data-alignment-unknown-words]")).to_contain_text(
        "does not treat them as verified supplied words"
    )
    expect(result.locator("[data-alignment-omitted]")).to_have_count(0)
    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics

    page.evaluate("() => window.BHFStudyCompanion.openResource('translation_comparison')")
    comparison = page.locator(".translation-comparison")
    expect(comparison).to_be_visible(timeout=30000)
    alignment_section = comparison.locator('[data-comparison-alignment="true"]')
    expect(alignment_section).to_be_visible(timeout=30000)
    comparison_assumption = alignment_section.locator(
        '[data-comparison-versification-assumption="device-local-mobile-lx4"]'
    )
    expect(comparison_assumption).to_be_visible()
    expect(comparison_assumption).to_contain_text("Versification has not been verified")
    table = alignment_section.locator('[data-comparison-alignment-verse="1"]')
    expect(table).to_be_visible()
    expect(table).to_contain_text("λόγος")
    expect(table).to_contain_text("G3056")
    unknown_words = alignment_section.locator(
        '[data-comparison-unknown-translation="device-local-mobile-lx4"]'
    )
    expect(unknown_words).to_be_visible()
    expect(unknown_words).to_contain_text("sanctuary")
    expect(unknown_words).to_contain_text("not verified supplied")
    assert alignment_section.locator("[data-comparison-supplied-translation]").count() == 0

    for request in requests:
        dump = _request_dump(request)
        assert SENTINEL_TRANSLATION_TEXT not in dump
        assert SENTINEL_SELECTED_PHRASE not in dump
        assert "<XMLBIBLE" not in dump
        assert "translation_xml" not in dump
        if "/api/lexicon/verse-tokens" in request.url:
            assert request.method == "GET"
            assert not (request.post_data or "")
            parsed = urlparse(request.url)
            params = dict(part.split("=", 1) for part in parsed.query.split("&") if "=" in part)
            assert set(params) == {"book", "chapter", "verse"}, request.url


def test_github_imported_translation_alignment_comparison_and_privacy(
    page, public_app_base_url
):
    github_sentinel = f"{SENTINEL_TRANSLATION_TEXT}-GITHUB"
    github_xml = _github_alignment_xml(github_sentinel)

    def handle_download(route):
        if route.request.url == _github_pinned_url("EnglishBereanBible.xml"):
            route.fulfill(
                status=200,
                headers={
                    "Content-Type": "text/plain; charset=utf-8",
                    "Access-Control-Allow-Origin": "*",
                },
                body=github_xml,
            )
            return
        route.abort("failed")

    requests = []
    page.on("request", lambda request: requests.append(request))
    page.route(GITHUB_RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    _import_github_bsb(page, github_xml)
    expect(page.locator('[data-testid="translation-select"]')).to_have_value("bsb")

    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "bsb");
          const payload = record?.payload || {};
          return {
            installation: payload.installation || {},
            translation: payload.dataset?.translation || {},
          };
        }
        """
    )
    assert stored["installation"]["device_local"] is True
    assert stored["installation"]["third_party"] is True
    assert stored["installation"]["origin"] == "github_import"
    assert stored["installation"]["versification_status"] == "unverified"
    assert stored["translation"]["versification_status"] == "unverified"

    select_passage(page, "Genesis", 1)
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=github_sentinel,
    )
    _select_text_in_active_verse(page, "created", verse=1)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    result = panel.locator("[data-alignment-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result.locator("[data-alignment-candidate]").first).to_contain_text("H1254")
    assumption = result.locator("[data-alignment-versification-assumption]")
    expect(assumption).to_contain_text("Versification has not been verified")
    expect(assumption).to_contain_text("BSB")
    expect(assumption).to_contain_text("assumes that its book order and verse numbers map directly")
    expect(result.locator("[data-alignment-unknown-words]")).to_contain_text(
        "does not treat them as verified supplied words"
    )
    expect(result.locator("[data-alignment-omitted]")).to_have_count(0)

    page.evaluate("() => window.BHFStudyCompanion.openResource('translation_comparison')")
    comparison = page.locator(".translation-comparison")
    expect(comparison).to_be_visible(timeout=30000)
    alignment_section = comparison.locator('[data-comparison-alignment="true"]')
    expect(alignment_section).to_be_visible(timeout=30000)
    comparison_assumption = alignment_section.locator(
        '[data-comparison-versification-assumption="bsb"]'
    )
    expect(comparison_assumption).to_be_visible()
    expect(comparison_assumption).to_contain_text("Versification has not been verified")
    table = alignment_section.locator('[data-comparison-alignment-verse="1"]')
    expect(table).to_be_visible()
    expect(table).to_contain_text("H1254")
    expect(table).to_contain_text("Unknown match")
    assert alignment_section.locator('[data-comparison-alignment-state="unknown_match"]').count() >= 1

    for request in requests:
        dump = _request_dump(request)
        assert github_sentinel not in dump
        assert "PRIVATE-SENTINEL-LX4-TRANSLATION" not in dump
        assert "<bible" not in dump
        if "/api/lexicon/verse-tokens" in request.url:
            assert request.method == "GET"
            assert not (request.post_data or "")
            parsed = urlparse(request.url)
            params = dict(part.split("=", 1) for part in parsed.query.split("&") if "=" in part)
            assert set(params) == {"book", "chapter", "verse"}, request.url
