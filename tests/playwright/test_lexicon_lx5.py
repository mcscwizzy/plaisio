from __future__ import annotations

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


def _select_verse(page, verse: int = 1) -> None:
    page.locator(
        f'#chapter-reader .reader-pane.is-active [data-verse="{verse}"] .verse-text'
    ).click()
    page.wait_for_function(
        "verse => window.BHFStudySelection?.getState?.().startVerse === verse",
        arg=verse,
    )


def _open_word_study(page) -> None:
    button = page.locator('[data-passage-action="word_study"]')
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.click()


def _open_lexicon_search(page) -> None:
    button = page.locator('[data-testid="lexicon-show-search"]').first
    expect(button).to_be_visible()
    button.click()
    expect(page.locator('[data-testid="lexicon-search-input"]')).to_be_visible()


def _search_lexicon(page, query: str, language: str = "all") -> None:
    page.locator('[data-testid="lexicon-language-filter"]').select_option(language)
    page.locator('[data-testid="lexicon-search-input"]').fill(query)
    page.locator('[data-testid="lexicon-search-button"]').click()


def test_lx5_word_study_shows_plain_grammar_contextual_sense_and_expanded_depth(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    _open_word_study(page)

    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    choices = panel.locator('[data-testid="word-study-token-choice"]')
    expect(choices.first).to_be_visible()
    logos_choice = choices.filter(has_text="λόγος").first
    expect(logos_choice).to_contain_text("G3056")
    logos_choice.click()

    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result).to_contain_text("λόγος")
    expect(result).to_contain_text("G3056")

    # Plain-language grammar stays primary; scholarly details and the source
    # expansion remain available in a disclosure.
    grammar = result.locator('[data-testid="word-study-grammar"]')
    expect(grammar).to_be_visible()
    expect(grammar).to_contain_text("Grammar in plain language")
    expect(grammar).to_contain_text("noun")
    expect(grammar).to_contain_text("masculine")
    expect(grammar).to_contain_text("singular")
    expect(grammar).to_contain_text("nominative")
    advanced = grammar.locator(".word-study-grammar-advanced")
    advanced.locator("summary").click()
    expect(advanced).to_contain_text("Original morphology code")
    expect(advanced).to_contain_text("N-NSM")
    expect(advanced).to_contain_text("Source expansion")
    expect(advanced).to_contain_text("STEPBible")
    expect(advanced).to_contain_text("CC BY 4.0")

    # The contextual sense is source-cited for John 1:1, not inferred from the
    # English translation or LX4 alignment candidates.
    contextual = result.locator('[data-testid="word-study-contextual-sense"]')
    expect(contextual).to_be_visible()
    expect(contextual).to_have_attribute("data-contextual-status", "attested")
    expect(contextual).to_contain_text("Contextual sense for John 1:1")
    expect(contextual).to_contain_text("Source-attested contextual sense")
    expect(contextual).to_contain_text("TBESG")
    expect(contextual).to_contain_text("Sense III")
    expect(contextual).to_contain_text("Divine Word or Logos")
    expect(contextual).to_contain_text("Source citation for John 1:1")
    expect(result.locator('[data-testid="word-study-contextual-sense"] [data-word-study-contextual-uncertainty]')).to_have_count(0)
    expect(contextual).to_contain_text("explicitly cites this verse for a numbered sense")

    # Expanded senses, semantic-domain status, root links, and attribution are
    # progressively disclosed rather than shown as one large block.
    depth = result.locator(".word-study-depth")
    expect(depth).to_have_attribute("data-depth-status", "expanded")
    expect(depth).to_contain_text("Expanded lexical data")
    senses_disclosure = depth.locator('[data-depth-section="expanded-senses"]')
    senses_disclosure.locator(":scope > summary").click()
    expect(senses_disclosure).to_contain_text("Expanded lexical senses and definitions")
    expect(senses_disclosure).to_contain_text("TBESG word")
    expect(senses_disclosure).to_contain_text("Source identifier G3056")
    expect(senses_disclosure).to_contain_text("16 senses")
    expect(senses_disclosure.locator("ol.word-study-depth-senses > li")).to_have_count(16)
    expect(senses_disclosure).to_contain_text("Of that by which the inward thought is expressed")
    definition_disclosure = senses_disclosure.locator("details.word-study-depth-definition")
    expect(definition_disclosure).not_to_have_attribute("open", "open")
    definition_disclosure.locator("summary").click()
    expect(definition_disclosure).to_contain_text("Full source entry definition")
    domains = depth.locator('[data-depth-section="semantic-domains"]')
    expect(domains).to_contain_text("(not imported)")
    domains.locator(":scope > summary").click()
    expect(domains).to_contain_text("No license-cleared semantic-domain dataset is imported in LX5")
    relations = depth.locator('[data-depth-section="relations"]')
    expect(relations).to_contain_text("(0 recorded)")
    relations.locator(":scope > summary").click()
    expect(relations.locator("[data-root-guardrail]")).to_contain_text("does not determine")
    provenance = depth.locator('[data-depth-section="depth-provenance"]')
    provenance.locator(":scope > summary").click()
    expect(provenance).to_contain_text("Tyndale House Cambridge and STEPBible.org")
    expect(provenance).to_contain_text("CC BY 4.0")
    expect(provenance).to_contain_text("5de0a47f35f0fc13dfe1430d104e5db8a4285f9c")

    capture_screenshot(page, artifacts_dir / "lexicon-lx5-desktop-word-study.png")
    set_theme(page, "dark")
    wait_for_panel_animations_idle(page)
    capture_screenshot(page, artifacts_dir / "lexicon-lx5-desktop-word-study-dark.png")

    # Opening the entry preserves the verse reference and therefore the
    # source-attested contextual sense in the Lexicon workspace.
    result.locator('[data-testid="word-study-open-entry"]').click()
    entry = panel.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry).to_be_visible(timeout=30000)
    expect(entry).to_contain_text("G3056")
    expect(entry).to_contain_text("λόγος")
    entry_contextual = entry.locator("[data-lexicon-contextual-sense]")
    expect(entry_contextual).to_have_attribute("data-contextual-status", "attested")
    expect(entry_contextual).to_contain_text("Contextual sense for John 1:1")
    expect(entry_contextual).to_contain_text("Sense III")
    expect(entry_contextual).to_contain_text("Source citation for John 1:1")
    entry_depth = entry.locator("[data-lexicon-expanded-depth]")
    expect(entry_depth).to_have_attribute("data-depth-status", "expanded")
    entry_senses = entry_depth.locator('[data-depth-section="expanded-senses"]')
    entry_senses.locator(":scope > summary").click()
    expect(entry_senses).to_contain_text("TBESG")
    expect(entry_senses).to_contain_text("Source identifier: G3056")
    expect(entry_senses).to_contain_text("Of that by which the inward thought is expressed")
    expect(entry_depth.locator('[data-depth-section="relations"] [data-root-guardrail]')).to_contain_text(
        "does not determine"
    )
    expect(entry_depth.locator('[data-depth-section="semantic-domains"]')).to_contain_text(
        "No license-cleared semantic-domain dataset is imported in LX5"
    )
    expect(entry).to_contain_text("No curated CKL word-study links are recorded")


def test_lx5_lexicon_workspace_hebrew_homographs_root_guardrail_and_strongs_only(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    select_passage(page, "Psalms", 23)
    _select_verse(page, 6)
    _open_word_study(page)
    expect(page.locator("#lexicon-panel [data-deterministic-study-result]")).to_be_visible(
        timeout=30000
    )
    _open_lexicon_search(page)
    workspace = page.locator("[data-lexicon-workspace-root]")

    _search_lexicon(page, "H2617", "hebrew")
    card = workspace.locator("[data-lexicon-result]").first
    expect(card).to_be_visible(timeout=30000)
    expect(card).to_contain_text("H2617")
    expect(card).to_contain_text("חֶסֶד")
    expect(card).to_contain_text("Expanded senses")
    rtl = card.locator(".lexicon-lemma-text").first.evaluate(
        "el => ({direction: getComputedStyle(el).direction, dir: el.getAttribute('dir'), lang: el.getAttribute('lang')})"
    )
    assert rtl == {"direction": "rtl", "dir": "rtl", "lang": "he"}, rtl

    card.locator('[data-testid="lexicon-open-entry"]').click()
    entry = workspace.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry).to_be_visible(timeout=30000)
    expect(entry).to_contain_text("H2617")
    expect(entry).to_contain_text("חֶסֶד")
    depth = entry.locator("[data-lexicon-expanded-depth]")
    expect(depth).to_have_attribute("data-depth-status", "expanded")
    senses = depth.locator('[data-depth-section="expanded-senses"]')
    senses.locator(":scope > summary").click()
    expect(senses).to_contain_text("2 source entries")
    expect(senses).to_contain_text("BDB I")
    expect(senses).to_contain_text("BDB II")
    expect(senses).to_contain_text("kindness")
    expect(senses).to_contain_text("shame")
    relations = depth.locator('[data-depth-section="relations"]')
    expect(relations).to_contain_text("recorded")
    relations.locator(":scope > summary").click()
    guardrail = relations.locator("[data-root-guardrail]")
    expect(guardrail).to_contain_text("does not determine")
    expect(relations).to_contain_text("Root links")
    expect(relations).to_contain_text("H2616")
    domains = depth.locator('[data-depth-section="semantic-domains"]')
    expect(domains).to_contain_text("not imported")
    domains.locator(":scope > summary").click()
    expect(domains).to_contain_text("No license-cleared semantic-domain dataset is imported in LX5")
    capture_screenshot(page, artifacts_dir / "lexicon-lx5-desktop-hebrew-depth.png")

    # Entries without expanded source data state that only a Strong's gloss is
    # available; no senses, roots, or contextual senses are invented.
    _search_lexicon(page, "H1723", "hebrew")
    gloss_card = workspace.locator("[data-lexicon-result]").first
    expect(gloss_card).to_contain_text("H1723")
    expect(gloss_card).to_contain_text("Strong's gloss only")
    gloss_card.locator('[data-testid="lexicon-open-entry"]').click()
    gloss_entry = workspace.locator('[data-testid="lexicon-entry-detail"]')
    expect(gloss_entry).to_be_visible(timeout=30000)
    strongs_only = gloss_entry.locator("[data-lexicon-expanded-depth]")
    expect(strongs_only).to_have_attribute("data-depth-status", "strongs_gloss_only")
    expect(strongs_only).to_contain_text("Strong's gloss only")
    expect(strongs_only).to_contain_text("Only a Strong's gloss is available")
    expect(strongs_only.locator("[data-depth-source]")).to_have_count(0)


def test_lx5_multiple_contextual_senses_show_uncertainty_and_mobile_has_no_overflow(
    page, public_app_base_url, artifacts_dir
):
    set_viewport(page, 390, 844, True)
    open_home(page, public_app_base_url)
    set_theme(page, "dark")
    select_passage(page, "John", 3)
    _select_verse(page, 8)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    choices = panel.locator('[data-testid="word-study-token-choice"]')
    expect(choices.first).to_be_visible()
    pneuma = choices.filter(has_text="πνεῦμα").first
    expect(pneuma).to_contain_text("G4151")
    pneuma.click()

    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    contextual = result.locator('[data-testid="word-study-contextual-sense"]')
    expect(contextual).to_be_visible()
    expect(contextual).to_have_attribute("data-contextual-status", "multiple_attested")
    expect(contextual).to_contain_text("Contextual sense for John 3:8")
    expect(contextual).to_contain_text("Multiple source-cited senses are possible for this reference")
    expect(contextual.locator("[data-word-study-contextual-uncertainty]")).to_contain_text(
        "do not settle a single contextual sense"
    )
    expect(contextual).to_contain_text("TBESG G4151G")
    expect(contextual).to_contain_text("TBESG G4151H")
    expect(contextual.locator("[data-contextual-sense-source]")).to_have_count(2)

    # Plain grammar remains available on mobile, and expanded depth stays
    # collapsed until the reader opens it.
    grammar = result.locator('[data-testid="word-study-grammar"]')
    expect(grammar).to_contain_text("Grammar in plain language")
    depth = result.locator(".word-study-depth")
    expect(depth).to_have_attribute("data-depth-status", "expanded")
    senses = depth.locator('[data-depth-section="expanded-senses"]')
    expect(senses).not_to_have_attribute("open", "open")
    senses.locator(":scope > summary").click()
    expect(senses.locator('[data-expanded-entry-id="tbesg:G4151G:G4151"]')).to_be_visible()
    expect(senses.locator('[data-expanded-entry-id="tbesg:G4151H:G4151"]')).to_be_visible()

    metrics = page.evaluate(
        "() => ({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})"
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"] + 1, metrics
    capture_screenshot(page, artifacts_dir / "lexicon-lx5-mobile-word-study-dark.png")
