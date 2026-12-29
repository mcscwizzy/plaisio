"""Measure Playwright Chromium rendering of Research Library and Narrative Explorer."""

import json
import statistics

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from bhf_web.app import app


def stats(values):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[index], 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
        "samples_ms": [round(value, 3) for value in values],
    }


def main():
    with TestClient(app) as client:
        research = client.get("/api/research/library?scope=all&limit=20")
        research.raise_for_status()
        assert len(research.json()["results"]) == 20
        narrative = client.get("/api/narrative-explorer/v1/passages/Genesis/6")
        narrative.raise_for_status()
        projection = narrative.json()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.set_content("<main></main>")
        page.add_script_tag(path="bhf_web/static/unified-research-library.js")
        page.add_script_tag(path="bhf_web/static/narrative-presentation-policy.js")
        page.add_script_tag(path="bhf_web/static/narrative-explorer.js")

        page.evaluate(
            "(body) => { window.fetch = async () => new Response(body); }",
            research.text,
        )
        initial = []
        refresh = []
        pagination = []
        for _ in range(12):
            initial.append(
                page.evaluate(
                    """async () => {
                  const host = document.querySelector('main');
                  const start = performance.now();
                  const session = BHFUnifiedResearchLibrary.create({host, state: {scope: 'all'}});
                  while (performance.now() - start < 5000 && host.querySelectorAll('.unified-research-record').length !== 20) {
                    await new Promise(requestAnimationFrame);
                  }
                  await new Promise(requestAnimationFrame);
                  if (host.querySelectorAll('.unified-research-record').length !== 20) throw Error('Expected 20 records');
                  const elapsed = performance.now() - start;
                  session.dispose();
                  return elapsed;
                }"""
                )
            )
        page.evaluate(
            """async () => {
              const host = document.querySelector('main');
              window.__researchSession = BHFUnifiedResearchLibrary.create({host, state: {scope: 'all'}});
              while (window.__researchSession && host.querySelectorAll('.unified-research-record').length !== 20) {
                await new Promise(requestAnimationFrame);
              }
            }"""
        )
        for index in range(8):
            refresh.append(
                page.evaluate(
                    """async (query) => {
                  const host = document.querySelector('main');
                  const start = performance.now();
                  window.__researchSession.setState({scope: 'all', query});
                  while (performance.now() - start < 5000 &&
                         (host.getAttribute('aria-busy') === 'true' || host.querySelectorAll('.unified-research-record').length !== 20)) {
                    await new Promise(requestAnimationFrame);
                  }
                  await new Promise(requestAnimationFrame);
                  if (host.querySelectorAll('.unified-research-record').length !== 20) throw Error('Expected 20 records after filter');
                  return performance.now() - start;
                }""",
                    "covenant" if index % 2 == 0 else "",
                )
            )
        for _ in range(6):
            pagination.append(
                page.evaluate(
                    """async () => {
                  const host = document.querySelector('main');
                  const next = host.querySelector('.unified-research-next');
                  if (!next) throw Error('Expected next pagination control');
                  const start = performance.now();
                  next.click();
                  while (performance.now() - start < 5000 &&
                         (host.getAttribute('aria-busy') === 'true' || host.querySelectorAll('.unified-research-record').length !== 20)) {
                    await new Promise(requestAnimationFrame);
                  }
                  await new Promise(requestAnimationFrame);
                  if (host.querySelectorAll('.unified-research-record').length !== 20) throw Error('Expected 20 records after page');
                  return performance.now() - start;
                }"""
                )
            )
        page.evaluate("() => window.__researchSession?.dispose()")

        narrative_samples = []
        for _ in range(15):
            narrative_samples.append(
                page.evaluate(
                    """(projection) => {
                  const host = document.querySelector('main');
                  const start = performance.now();
                  const node = BHFNarrativeExplorer.renderOverview(projection);
                  host.replaceChildren(node);
                  const elapsed = performance.now() - start;
                  return {elapsed, nodes: node.querySelectorAll('*').length};
                }""",
                    projection,
                )
            )
        print(
            json.dumps(
                {
                    "research_library_initial_20_records": stats(initial),
                }
            ),
            flush=True,
        )
        print(
            json.dumps(
                {
                    "research_library_filter_refresh": stats(refresh),
                }
            ),
            flush=True,
        )
        print(
            json.dumps(
                {
                    "research_library_next_page_refresh": stats(pagination),
                }
            ),
            flush=True,
        )
        timings = [item["elapsed"] for item in narrative_samples]
        print(
            json.dumps(
                {
                    "narrative_explorer_overview_render": stats(timings),
                    "projection_items": len(projection.get("items", [])),
                    "dom_nodes": narrative_samples[-1]["nodes"],
                    "projection_bytes": len(narrative.content),
                }
            ),
            flush=True,
        )
        browser.close()


if __name__ == "__main__":
    main()
