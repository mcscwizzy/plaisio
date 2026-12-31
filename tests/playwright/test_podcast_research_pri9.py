"""PRI9 Playwright acceptance using temporary synthetic public podcast sources.

No synthetic source is registered in the repository registry or deployed to a
live app. The server runs locally in an isolated temporary environment.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from tests.playwright.support import (
    DEFAULT_RESEARCH_TIMEOUT_MS,
    capture_screenshot,
    open_home,
    select_passage,
    set_viewport,
)
from tests.test_podcast_research_pri9 import (
    PRIO9_ALPHA,
    PRIO9_BETA,
    _observation,
    _synthetic_environment,
    _write_public_source,
)


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]


def _screenshot_dir(artifacts_dir: Path) -> Path:
    configured = os.environ.get("BHF_PRI9_SCREENSHOT_DIR", "").strip()
    return Path(configured) if configured else artifacts_dir / "pri9"


def _metric_mark() -> float:
    return time.perf_counter()


def _write_metrics(payload: dict) -> None:
    configured = os.environ.get("BHF_PRI9_BROWSER_METRICS", "").strip()
    if not configured:
        return
    path = Path(configured)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


def test_pri9_research_library_and_narrative_explorer_render_synthetic_sources(
    page, tmp_path, monkeypatch, artifacts_dir
):
    from bhf_web.services import podcast_public

    environment = _synthetic_environment(tmp_path, monkeypatch)
    alpha_artifact = dict(environment["alpha_artifact"])
    alpha_artifact["observations"] = [
        *alpha_artifact["observations"],
        _observation(
            PRIO9_ALPHA,
            "alpha-obs-3",
            episode_id="alpha-ep-3",
            episode_title="Synthetic Alpha Titus episode",
            text=(
                "Synthetic Alpha observation about Titus 1:1-4 for unique "
                "category rendering."
            ),
            relationships=[{
                "reference": "Titus 1:1-4",
                "role": "primary",
                "relationship_type": "primary_passage",
                "relationship_basis": "explicit",
            }],
        ),
    ]
    _write_public_source(environment["publication_root"], PRIO9_ALPHA, alpha_artifact)
    podcast_public.clear_cache()
    metrics: dict = {"synthetic_sources": [PRIO9_ALPHA, PRIO9_BETA]}
    screenshot_dir = _screenshot_dir(artifacts_dir)
    try:
        from tests.playwright.support import isolated_app_server

        with isolated_app_server(
            prefix="playwright-pri9-",
            test_mode=True,
            explorer_enabled=True,
            editorial_preview_enabled=False,
        ) as base_url:
            # Confirm the isolated server loaded only the temporary synthetic
            # registry and does not require a live or hosted deployment.
            import requests

            metadata = requests.get(
                f"{base_url}/api/research/podcast-sources", timeout=30
            )
            assert metadata.status_code == 200
            source_ids = {
                item["source_id"]: item for item in metadata.json()["sources"]
            }
            assert source_ids[PRIO9_ALPHA]["status"] == "available"
            assert source_ids[PRIO9_BETA]["status"] == "available"

            set_viewport(page, 1440, 1100, False)
            open_home(page, base_url)
            page.locator('[data-testid="app-dock-explore"]').click()
            page.wait_for_function(
                "() => window.BHFStudyCompanion?.getState?.().mode === 'explore'"
            )
            expect(page.locator("[data-companion-explore-catalogue]")).to_be_visible()
            research_button = (
                page.locator("[data-companion-explore-catalogue] button")
                .filter(has_text="Research Library")
                .first
            )
            expect(research_button).to_be_visible()
            started = _metric_mark()
            research_button.click()
            library = page.locator("[data-companion-resource-host] .unified-research-library")
            expect(library).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            source_select = library.locator('.unified-research-filters select[name="source"]')
            expect(source_select).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            expect(
                source_select.locator(f'option[value="{PRIO9_ALPHA}"]')
            ).to_be_attached(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            expect(
                source_select.locator(f'option[value="{PRIO9_BETA}"]')
            ).to_be_attached(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            metrics["research_library_open_ms"] = round((_metric_mark() - started) * 1000, 2)

            source_select.select_option(value=PRIO9_ALPHA)
            started = _metric_mark()
            library.locator('.unified-research-submit').click()
            page.wait_for_function(
                """() => {
                  const records = document.querySelectorAll(
                    '[data-companion-resource-host] .unified-research-record'
                  );
                  return records.length > 0 && Array.from(records).every(
                    (record) => record.textContent.includes('Synthetic Alpha') || record.textContent.includes('PRI9 Synthetic Alpha')
                  );
                }""",
                timeout=DEFAULT_RESEARCH_TIMEOUT_MS,
            )
            expect(library).to_contain_text("Synthetic Alpha episode one")
            expect(library).to_contain_text("Synthetic Alpha Podcast")
            expect(library).to_contain_text(
                "Synthetic Alpha source disclosure label for published research."
            )
            expect(library).to_contain_text("Synthetic competing interpretation A.")
            expect(library).to_contain_text("Explicit Scripture relationship")
            expect(library).to_contain_text("Inferred Scripture relationship")
            metrics["research_library_source_filter_ms"] = round(
                (_metric_mark() - started) * 1000, 2
            )
            capture_screenshot(
                page, screenshot_dir / "pri9-research-library-synthetic-alpha.png"
            )

            started = _metric_mark()
            detail_button = library.locator('.unified-research-detail').first
            detail_button.click()
            detail_host = page.locator("[data-companion-resource-host]")
            expect(detail_host).to_contain_text(
                "Synthetic Alpha Podcast", timeout=DEFAULT_RESEARCH_TIMEOUT_MS
            )
            expect(detail_host).to_contain_text(
                "Synthetic Alpha source disclosure label for published research."
            )
            expect(
                detail_host.get_by_role("link", name="Open official episode")
            ).to_have_attribute(
                "href", "https://example.org/synthetic-alpha/episodes/alpha-ep-1"
            )
            expect(detail_host).to_contain_text("Synthetic competing interpretation")
            metrics["podcast_detail_render_ms"] = round((_metric_mark() - started) * 1000, 2)
            capture_screenshot(
                page, screenshot_dir / "pri9-podcast-detail-synthetic-alpha.png"
            )

            # Return to the reader, leave the resource detail, and open
            # Narrative Explorer for Titus 1. The temporary synthetic-only
            # observation is the only preview in its category, so the browser
            # exercises generic source attribution and disclosure rendering.
            page.locator('[data-testid="app-dock-bible"]').click()
            page.wait_for_function(
                "() => document.body.dataset.appSection === 'bible'"
            )
            back_button = page.locator("[data-companion-back]")
            if back_button.is_visible():
                back_button.click()
            expect(page.locator("[data-companion-overview]")).to_be_visible()
            select_passage(page, "Titus", "1")
            page.wait_for_function(
                "() => window.BHFStudySelection?.getState?.().reference === 'Titus 1'"
            )
            narrative_button = page.locator('[data-testid="companion-narrative-explorer"]')
            expect(narrative_button).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            started = _metric_mark()
            narrative_button.click()
            explorer = page.locator(".narrative-explorer")
            expect(explorer).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            category = explorer.locator(
                '[data-section-id="divine_council_cosmic_geography"]'
            )
            expect(category).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
            category.click()
            page.wait_for_function(
                """() => {
                  const explorer = document.querySelector('.narrative-explorer');
                  if (!explorer) return false;
                  return Array.from(explorer.querySelectorAll('article.narrative-explorer-item'))
                    .some((item) => item.textContent.includes('Synthetic Alpha Titus episode'));
                }""",
                timeout=DEFAULT_RESEARCH_TIMEOUT_MS,
            )
            alpha_item = explorer.locator("article.narrative-explorer-item").filter(
                has_text="Synthetic Alpha Titus episode"
            ).first
            expect(alpha_item).to_be_visible()
            alpha_item.locator("details.narrative-explorer-provenance summary").click()
            expect(alpha_item).to_contain_text(
                "Synthetic Alpha source disclosure label for published research."
            )
            metrics["narrative_explorer_category_render_ms"] = round(
                (_metric_mark() - started) * 1000, 2
            )
            capture_screenshot(
                page, screenshot_dir / "pri9-narrative-explorer-synthetic-alpha.png"
            )
            metrics["screenshots"] = {
                "research_library": str(
                    screenshot_dir / "pri9-research-library-synthetic-alpha.png"
                ),
                "podcast_detail": str(
                    screenshot_dir / "pri9-podcast-detail-synthetic-alpha.png"
                ),
                "narrative_explorer": str(
                    screenshot_dir / "pri9-narrative-explorer-synthetic-alpha.png"
                ),
            }
            metrics["status"] = "passed"
            _write_metrics(metrics)
    finally:
        podcast_public.clear_cache()
        if "status" not in metrics:
            metrics["status"] = "failed"
            _write_metrics(metrics)
