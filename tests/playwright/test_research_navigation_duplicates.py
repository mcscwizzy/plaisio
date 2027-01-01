from __future__ import annotations

import pytest

from tests.playwright.support import (
    open_home,
    set_theme,
    set_viewport,
    wait_for_panel_animations_idle,
)


pytest_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)

pytestmark = [pytest.mark.playwright]

WIDTHS = (320, 375, 390, 430, 768, 1024, 1440)


def _open_explore(page, base_url: str) -> None:
    open_home(page, base_url)
    page.select_option('[data-testid="book-select"]', "John")
    page.select_option('[data-testid="chapter-input"]', "10")
    page.wait_for_function(
        """() => {
          const state = window.BHFStudySelection?.getState?.();
          return state?.book === "John"
            && String(state.chapter) === "10"
            && !(state.selectedVerses || []).length;
        }"""
    )
    wait_for_panel_animations_idle(page)
    page.locator('[data-testid="app-dock-explore"]').click()
    page.wait_for_function(
        "() => window.BHFStudyCompanion?.getState?.().mode === 'explore'"
    )
    wait_for_panel_animations_idle(page)


def _explore_inventory(page):
    return page.evaluate(
        """() => {
          const visible = (el) => {
            if (!el) return false;
            const style = getComputedStyle(el);
            if (style.display === "none" || style.visibility === "hidden") return false;
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
          };
          const label = (el) => (
            el.querySelector("strong")?.textContent || el.textContent || ""
          ).trim().replace(/\\s+/g, " ");
          const destination = (el) => {
            if (el.tagName === "A") return `href:${el.getAttribute("href")}`;
            return [
              el.dataset.companionResource || "",
              el.dataset.companionResourceMode || "",
              el.dataset.companionResearchSubject || "",
              el.dataset.companionResearchState || "",
            ].join("|");
          };
          const panel = document.querySelector("[data-study-companion]");
          const recommended = Array.from(panel.querySelectorAll(
            "[data-companion-recommended] [data-companion-resource]"
          )).filter(visible);
          const deeper = Array.from(panel.querySelectorAll(
            "[data-companion-deeper] [data-companion-resource], [data-companion-deeper] a[href]"
          )).filter(visible);
          const links = Array.from(panel.querySelectorAll(
            "[data-companion-overview] a[href]"
          )).filter(visible);
          const primary = Array.from(panel.querySelectorAll(
            ".companion-dig-deeper-entry button, .companion-dig-deeper-entry a[href]"
          )).filter(visible);
          const digDeeperNav = panel.querySelector(".companion-dig-deeper-subjects");
          const digDeeperButtons = Array.from(panel.querySelectorAll(
            ".companion-dig-deeper-subjects button"
          ));
          return {
            theme: document.documentElement.dataset.theme || "",
            recommendedLabels: recommended.map(label),
            recommendedDestinations: recommended.map(destination),
            deeperLabels: deeper.map(label),
            deeperDestinations: deeper.map(destination),
            linkHrefs: links.map((el) => el.getAttribute("href")),
            primaryLabels: primary.map(label),
            digDeeperNavHiddenAttribute: Boolean(digDeeperNav?.hidden),
            digDeeperNavDisplay: digDeeperNav ? getComputedStyle(digDeeperNav).display : "",
            digDeeperButtonsTotal: digDeeperButtons.length,
            digDeeperButtonsVisible: digDeeperButtons.filter(visible).length,
            digDeeperButtonsHiddenByAncestor: digDeeperButtons.filter(
              (button) => Boolean(button.closest("[hidden]"))
            ).length,
            narrativeTitle: document.querySelector(
              '.companion-dig-deeper-entry [data-testid="companion-narrative-explorer"] strong'
            )?.textContent.trim() || "",
          };
        }"""
    )


def _library_inventory(page):
    return page.evaluate(
        """() => {
          const library = document.querySelector(
            "[data-companion-resource-host] .unified-research-library"
          );
          if (!library) return null;
          const visible = (el) => {
            const style = getComputedStyle(el);
            if (style.display === "none" || style.visibility === "hidden") return false;
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0;
          };
          return {
            navLabels: Array.from(
              library.querySelectorAll(".unified-research-collections button")
            ).filter(visible).map((button) => button.textContent.trim()),
            footerLinks: library.querySelectorAll(".unified-research-footer-links").length,
            subjectOptions: Array.from(
              library.querySelectorAll('select[name="subject"] option')
            ).map((option) => option.textContent.trim()),
            resultActionLabels: Array.from(
              library.querySelectorAll(".unified-research-results button")
            ).filter(visible).map((button) => button.textContent.trim()),
          };
        }"""
    )


def test_explore_and_library_keep_unique_visible_research_destinations_across_widths_and_themes(
    page, explorer_preview_app_base_url
):
    for width in WIDTHS:
        height = 844 if width <= 430 else 1000 if width <= 768 else 1200
        set_viewport(page, width, height)
        _open_explore(page, explorer_preview_app_base_url)

        for theme in ("light", "dark"):
            set_theme(page, theme)
            inventory = _explore_inventory(page)
            assert inventory["theme"] == theme
            assert inventory["digDeeperNavHiddenAttribute"] is True
            assert inventory["digDeeperNavDisplay"] == "none"
            assert inventory["digDeeperButtonsTotal"] == 6
            assert inventory["digDeeperButtonsVisible"] == 0
            assert inventory["digDeeperButtonsHiddenByAncestor"] == inventory["digDeeperButtonsTotal"]
            assert inventory["narrativeTitle"] == "Narrative Explorer"
            assert inventory["primaryLabels"] == ["Narrative Explorer"]
            assert len(inventory["recommendedLabels"]) == 7
            assert len(set(inventory["recommendedLabels"])) == 7
            assert len(set(inventory["recommendedDestinations"])) == len(inventory["recommendedDestinations"])
            assert len(inventory["deeperLabels"]) >= 6
            assert len(set(inventory["deeperLabels"])) == len(inventory["deeperLabels"])
            assert len(set(inventory["deeperDestinations"])) == len(inventory["deeperDestinations"])
            assert len(set(inventory["linkHrefs"])) == len(inventory["linkHrefs"])
            combined_labels = [
                *inventory["primaryLabels"],
                *inventory["recommendedLabels"],
                *inventory["deeperLabels"],
            ]
            assert len(set(combined_labels)) == len(combined_labels)

        library_button = page.locator(
            '[data-companion-deeper] [data-companion-resource="browse_research"]'
        ).filter(has_text="Research Library").first
        library_button.scroll_into_view_if_needed()
        library_button.click()
        page.locator(
            "[data-companion-resource-host] .unified-research-library"
        ).wait_for(state="visible")
        for theme in ("light", "dark"):
            set_theme(page, theme)
            inventory = _library_inventory(page)
            assert inventory is not None
            assert len(inventory["navLabels"]) >= 6
            assert len(set(inventory["navLabels"])) == len(inventory["navLabels"])
            assert inventory["footerLinks"] == 0
            assert len(inventory["subjectOptions"]) == 8
            assert len(set(inventory["subjectOptions"])) == 8
