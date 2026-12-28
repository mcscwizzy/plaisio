from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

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

PACK_URL = "/static/data/lexicon/lexicon-pack.json.gz"
MANIFEST_URL = "/static/data/lexicon/lexicon-pack.manifest.json"
PACK_SHA256 = "29ae52cfcf3bc8a1fc1675e079c092a0ea7cebbd3e3fde97a784a532b0a868f9"
PACK_VERSION = "lx6-67b3b000bef50a0c"
PERSONAL_SENTINEL = "PRIVATE_LX6_PERSONAL_DATA_SENTINEL_3e9a"


def _install_slow_pack_fetch(page, *, chunks: int = 8, delay_ms: int = 250) -> None:
    page.evaluate(
        """({chunks, delayMs}) => {
          window.__lx6OriginalFetch = window.fetch;
          window.fetch = async (input, init) => {
            const url = typeof input === "string" ? input : (input && input.url) || "";
            if (!url.includes("/static/data/lexicon/lexicon-pack.json.gz")) {
              return window.__lx6OriginalFetch(input, init);
            }
            const response = await window.__lx6OriginalFetch(input, init);
            const buffer = await response.arrayBuffer();
            const chunkSize = Math.ceil(buffer.byteLength / chunks);
            let index = 0;
            const stream = new ReadableStream({
              async pull(controller) {
                if (index >= chunks) {
                  controller.close();
                  return;
                }
                await new Promise((resolve) => setTimeout(resolve, delayMs));
                const start = index * chunkSize;
                const end = Math.min(buffer.byteLength, start + chunkSize);
                controller.enqueue(new Uint8Array(buffer.slice(start, end)));
                index += 1;
              },
            });
            return new Response(stream, {
              status: 200,
              headers: {"Content-Type": "application/gzip"},
            });
          };
        }""",
        {"chunks": chunks, "delayMs": delay_ms},
    )


def _restore_pack_fetch(page) -> None:
    page.evaluate("() => { if (window.__lx6OriginalFetch) window.fetch = window.__lx6OriginalFetch; }")


def _open_settings(page):
    page.locator('[data-testid="reader-controls-trigger"]').click()
    sheet = page.locator("#reader-controls-sheet")
    expect(sheet).to_be_visible()
    manager = sheet.locator("[data-lexicon-offline-manager]")
    manager.scroll_into_view_if_needed()
    page.wait_for_function(
        "() => document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState"
    )
    return sheet, manager


def _set_network_throttle(context, page, download_bytes_per_second: int) -> None:
    client = context.new_cdp_session(page)
    client.send("Network.enable")
    client.send(
        "Network.emulateNetworkConditions",
        {
            "offline": False,
            "latency": 15,
            "downloadThroughput": download_bytes_per_second,
            "uploadThroughput": download_bytes_per_second,
        },
    )
    page._lx6_cdp_client = client


def _clear_network_throttle(context, page) -> None:
    client = context.new_cdp_session(page)
    client.send("Network.enable")
    client.send(
        "Network.emulateNetworkConditions",
        {
            "offline": False,
            "latency": 0,
            "downloadThroughput": -1,
            "uploadThroughput": -1,
        },
    )


def _seed_personal_data(page) -> None:
    page.evaluate(
        """sentinel => {
          return (async () => {
            const db = window.BHFOfflineDB;
            await db.put("notes", {
              id: "lx6-note",
              book: "John",
              chapter: 1,
              verse: 1,
              text: sentinel,
              updated_at: "2026-12-27T00:00:00Z",
            });
            await db.put("highlights", {
              id: "lx6-highlight",
              book: "John",
              chapter: 1,
              verse: 1,
              text: sentinel,
              created_at: "2026-12-27T00:00:00Z",
            });
            await db.put("savedStudies", {
              id: "lx6-study",
              title: sentinel,
              reference: "John 1:1",
              created_at: "2026-12-27T00:00:00Z",
            });
            await db.put("translations", {
              id: "lx6-device-translation",
              payload: {
                id: "lx6-device-translation",
                translation_id: "lx6-device-translation",
                label: sentinel,
                installation: { device_local: true },
                verses: { "John 1:1": sentinel },
              },
            });
          })();
        }""",
        PERSONAL_SENTINEL,
    )


def _personal_rows_present(page) -> dict:
    return page.evaluate(
        """() => (async () => {
          const db = window.BHFOfflineDB;
          const note = await db.get("notes", "lx6-note");
          const highlight = await db.get("highlights", "lx6-highlight");
          const study = await db.get("savedStudies", "lx6-study");
          const translation = await db.get("translations", "lx6-device-translation");
          return {
            note: Boolean(note && String(note.text || "").includes("PRIVATE_LX6_PERSONAL_DATA_SENTINEL_3e9a")),
            highlight: Boolean(highlight && String(highlight.text || "").includes("PRIVATE_LX6_PERSONAL_DATA_SENTINEL_3e9a")),
            study: Boolean(study && String(study.title || "").includes("PRIVATE_LX6_PERSONAL_DATA_SENTINEL_3e9a")),
            translation: Boolean(translation && JSON.stringify(translation.payload || {}).includes("PRIVATE_LX6_PERSONAL_DATA_SENTINEL_3e9a")),
          };
        })()"""
    )


def _open_word_study(page) -> None:
    button = page.locator('[data-passage-action="word_study"]')
    expect(button).to_be_visible()
    expect(button).to_be_enabled()
    button.click()


def _select_verse(page, verse: int = 1) -> None:
    page.locator(
        f'#chapter-reader .reader-pane.is-active [data-verse="{verse}"] .verse-text'
    ).click()
    page.wait_for_function(
        "verse => window.BHFStudySelection?.getState?.().startVerse === verse",
        arg=verse,
    )


def _select_text_in_active_verse(page, phrase: str, verse: int = 1) -> None:
    page.evaluate(
        """({phrase, verse}) => {
          const root = document.querySelector(
            `#chapter-reader .reader-pane.is-active [data-verse="${verse}"] .verse-text`
          ) || document.querySelector(`#chapter-reader [data-verse="${verse}"] .verse-text`);
          if (!root) throw new Error("verse text not found");
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          const nodes = [];
          let full = "";
          while (walker.nextNode()) {
            nodes.push({node: walker.currentNode, start: full.length});
            full += walker.currentNode.textContent || "";
          }
          const start = full.indexOf(phrase);
          if (start < 0) throw new Error(`phrase not found: ${phrase}`);
          const end = start + phrase.length;
          const locate = (offset) => {
            for (const entry of nodes) {
              const length = (entry.node.textContent || "").length;
              if (offset <= entry.start + length) {
                return {node: entry.node, offset: Math.max(0, offset - entry.start)};
              }
            }
            const last = nodes[nodes.length - 1];
            return {node: last.node, offset: (last.node.textContent || "").length};
          };
          const from = locate(start);
          const to = locate(end);
          const range = document.createRange();
          range.setStart(from.node, from.offset);
          range.setEnd(to.node, to.offset);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          document.dispatchEvent(new Event("selectionchange"));
        }""",
        {"phrase": phrase, "verse": verse},
    )
    page.wait_for_function(
        "phrase => window.BHFStudySelection?.getState?.().textSelection === true "
        "&& window.BHFStudySelection.getState().selectedText.includes(phrase)",
        arg=phrase,
    )


def test_lx6_settings_download_progress_retry_update_remove_and_privacy(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    _open_settings(page)
    manager = page.locator("[data-lexicon-offline-manager]")
    expect(manager.locator('[data-testid="lexicon-offline-size"]')).to_contain_text(
        "8.42 MB (8,832,836 bytes)"
    )
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "Not installed"
    )
    install = manager.locator('[data-testid="lexicon-offline-install"]')
    cancel = manager.locator('[data-testid="lexicon-offline-cancel"]')
    remove = manager.locator('[data-testid="lexicon-offline-remove"]')
    progress = manager.locator('[data-testid="lexicon-offline-progress"]')
    error = manager.locator('[data-testid="lexicon-offline-error"]')
    expect(install).to_be_visible()
    expect(install).to_be_enabled()
    expect(install).to_have_text("Download offline lexicon")
    expect(cancel).to_be_hidden()
    expect(remove).to_be_hidden()
    expect(progress).to_be_hidden()
    expect(error).to_be_hidden()
    expect(manager).to_contain_text("never downloads the full lexical database automatically")
    expect(manager).to_contain_text("Removing the offline lexicon deletes only the lexical pack")
    expect(manager).to_contain_text("Semantic domains, curated CKL research links")
    capture_screenshot(page, artifacts_dir / "lx6-settings-desktop.png")

    _seed_personal_data(page)

    # First attempt fails and remains explicitly not installed; retry works.
    # Override fetch in the page because the active service worker bypasses
    # /static/data/lexicon/ and Playwright page routes do not see SW fetches.
    page.evaluate(
        """() => {
          window.__lx6OriginalFetch = window.fetch;
          let failed = false;
          window.fetch = (input, init) => {
            const url = typeof input === "string" ? input : (input && input.url) || "";
            if (!failed && url.includes("/static/data/lexicon/lexicon-pack.json.gz")) {
              failed = true;
              return Promise.reject(new TypeError("Failed to fetch"));
            }
            return window.__lx6OriginalFetch(input, init);
          };
        }"""
    )
    install.click()
    expect(error).to_be_visible(timeout=30000)
    expect(error).to_contain_text("Could not download the offline lexicon")
    expect(manager).to_have_attribute("data-lexicon-offline-installed", "false")
    expect(manager).to_have_attribute("data-lexicon-offline-state", "failed")
    expect(install).to_be_visible()
    expect(install).to_have_text("Retry download")
    expect(remove).to_be_hidden()
    assert page.evaluate("() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r || null)") is None
    page.evaluate("() => { window.fetch = window.__lx6OriginalFetch; }")

    # Retry with a slow streamed response so progress is observable before
    # installation completes.
    _install_slow_pack_fetch(page, chunks=10, delay_ms=250)
    try:
        install.click()
        expect(manager).to_have_attribute("data-lexicon-offline-state", "download", timeout=5000)
        expect(progress).to_be_visible()
        expect(cancel).to_be_visible()
        expect(cancel).to_be_enabled()
        expect(manager.locator('[data-lexicon-offline-status]')).to_contain_text(
            "Downloading offline lexicon"
        )
        expect(manager.locator('[data-lexicon-offline-progress]')).not_to_have_js_property(
            "hidden", True
        )
        expect(manager).to_have_attribute(
            "data-lexicon-offline-state", "installed", timeout=60000
        )
    finally:
        _restore_pack_fetch(page)

    expect(manager).to_have_attribute("data-lexicon-offline-installed", "true")
    expect(manager).to_have_attribute("data-lexicon-offline-version", PACK_VERSION)
    expect(manager).to_have_attribute("data-lexicon-offline-available-version", PACK_VERSION)
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "Installed"
    )
    expect(manager.locator('[data-lexicon-offline-installed-version]')).to_have_text(PACK_VERSION)
    expect(manager.locator('[data-lexicon-offline-version]')).to_contain_text(PACK_VERSION)
    expect(progress).to_be_hidden()
    expect(cancel).to_be_hidden()
    expect(remove).to_be_visible()
    expect(remove).to_be_enabled()
    expect(install).to_be_hidden()
    assert page.evaluate(
        """() => (async () => {
          const record = await window.BHFLexiconOfflinePack.readStoredPack();
          const metadata = await window.BHFOfflineDB.get("metadata", "pack:lexicon");
          return {
            version: record.version,
            sha256: record.sha256,
            bytes: record.bytes,
            hasPayload: record.payload instanceof ArrayBuffer,
            metadataVersion: metadata.payload.pack_version,
            metadataBytes: metadata.payload.bytes,
          };
        })()"""
    ) == {
        "version": PACK_VERSION,
        "sha256": PACK_SHA256,
        "bytes": 8_832_836,
        "hasPayload": True,
        "metadataVersion": PACK_VERSION,
        "metadataBytes": 8_832_836,
    }
    capture_screenshot(page, artifacts_dir / "lx6-settings-installed-desktop.png")

    # A changed manifest version is surfaced before an update is installed.
    real_manifest = requests.get(
        f"{public_app_base_url}{MANIFEST_URL}", timeout=15
    ).json()
    future_manifest = dict(real_manifest)
    future_manifest["pack_version"] = f"{PACK_VERSION}-next"

    page.evaluate(
        """manifest => {
          window.__lx6OriginalFetch = window.fetch;
          window.fetch = (input, init) => {
            const url = typeof input === "string" ? input : (input && input.url) || "";
            if (url.includes("/static/data/lexicon/lexicon-pack.manifest.json")) {
              return Promise.resolve(new Response(JSON.stringify(manifest), {
                status: 200,
                headers: {"Content-Type": "application/json"},
              }));
            }
            return window.__lx6OriginalFetch(input, init);
          };
        }""",
        future_manifest,
    )
    page.evaluate(
        """async () => {
          const manifest = await window.BHFLexiconOfflinePack.fetchManifest({force: true});
          await window.BHFLexiconOfflinePack.refresh({manifest});
        }"""
    )
    update_notice = manager.locator('[data-testid="lexicon-offline-update"]')
    expect(update_notice).to_be_visible()
    expect(update_notice).to_contain_text("Update available")
    expect(update_notice).to_contain_text(future_manifest["pack_version"])
    expect(manager).to_have_attribute("data-lexicon-offline-update-available", "true")
    expect(install).to_be_visible()
    expect(install).to_have_text("Update offline lexicon")
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "update available"
    )
    page.evaluate("() => { window.fetch = window.__lx6OriginalFetch; }")
    page.evaluate(
        """async () => {
          const manifest = await window.BHFLexiconOfflinePack.fetchManifest({force: true});
          await window.BHFLexiconOfflinePack.refresh({manifest});
        }"""
    )
    expect(update_notice).to_be_hidden()
    expect(install).to_be_hidden()
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "up to date"
    )

    # Clearing rebuildable caches keeps the explicitly installed lexicon pack
    # and device-local personal records.
    clear_result = page.evaluate(
        """() => window.BHFOfflineDB.clearRebuildableCaches()"""
    )
    assert clear_result["preserved_device_translations"] is True
    assert page.evaluate(
        """() => (async () => {
          const record = await window.BHFLexiconOfflinePack.readStoredPack();
          const metadata = await window.BHFLexiconOfflinePack.refresh();
          return { version: record && record.version, installed: metadata.installed };
        })()"""
    ) == {"version": PACK_VERSION, "installed": True}
    assert _personal_rows_present(page) == {
        "note": True,
        "highlight": True,
        "study": True,
        "translation": True,
    }

    remove.click()
    expect(manager).to_have_attribute("data-lexicon-offline-installed", "false", timeout=30000)
    expect(manager).to_have_attribute("data-lexicon-offline-state", "not_installed")
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "Not installed"
    )
    expect(manager.locator('[data-lexicon-offline-installed-version]')).to_have_text(
        "Not installed"
    )
    expect(remove).to_be_hidden()
    expect(install).to_be_visible()
    expect(install).to_be_enabled()
    expect(error).to_be_hidden()
    assert page.evaluate(
        """() => (async () => {
          const record = await window.BHFLexiconOfflinePack.readStoredPack();
          const metadata = await window.BHFOfflineDB.get("metadata", "pack:lexicon");
          return { record: record || null, metadata: metadata || null };
        })()"""
    ) == {"record": None, "metadata": None}
    # Personal notes, highlights, saved studies, and imported translations stay
    # intact after removing the offline lexicon.
    assert _personal_rows_present(page) == {
        "note": True,
        "highlight": True,
        "study": True,
        "translation": True,
    }


def test_lx6_cancel_download_leaves_nothing_installed_and_allows_retry(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    _open_settings(page)
    manager = page.locator("[data-lexicon-offline-manager]")
    install = manager.locator('[data-testid="lexicon-offline-install"]')
    cancel = manager.locator('[data-testid="lexicon-offline-cancel"]')
    progress = manager.locator('[data-testid="lexicon-offline-progress"]')
    expect(install).to_be_enabled()

    _install_slow_pack_fetch(page, chunks=12, delay_ms=250)
    try:
        install.click()
        expect(manager).to_have_attribute("data-lexicon-offline-state", "download", timeout=5000)
        expect(cancel).to_be_visible()
        expect(cancel).to_be_enabled()
        expect(progress).to_be_visible()
        cancel.click()
        expect(manager).to_have_attribute("data-lexicon-offline-state", "cancelled", timeout=30000)
    finally:
        _restore_pack_fetch(page)
    expect(manager).to_have_attribute("data-lexicon-offline-installed", "false")
    expect(manager.locator('[data-testid="lexicon-offline-status"]')).to_contain_text(
        "Download cancelled"
    )
    expect(manager.locator('[data-lexicon-offline-installed-version]')).to_have_text(
        "Not installed"
    )
    expect(progress).to_be_hidden()
    expect(cancel).to_be_hidden()
    expect(install).to_be_visible()
    expect(install).to_have_text("Retry download")
    assert page.evaluate(
        "() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r || null)"
    ) is None
    assert page.evaluate(
        "() => window.BHFOfflineDB.get('metadata', 'pack:lexicon').then((r) => r || null)"
    ) is None

    install.click()
    expect(manager).to_have_attribute("data-lexicon-offline-state", "installed", timeout=60000)
    expect(manager).to_have_attribute("data-lexicon-offline-installed", "true")
    expect(manager).to_have_attribute("data-lexicon-offline-version", PACK_VERSION)


def test_lx6_corrupted_pack_is_removed_and_recovery_does_not_use_corrupt_data(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    _open_settings(page)
    manager = page.locator("[data-lexicon-offline-manager]")
    install = manager.locator('[data-testid="lexicon-offline-install"]')
    expect(install).to_be_enabled()
    page.evaluate("() => window.BHFLexiconOfflinePack.install()")
    expect(manager).to_have_attribute("data-lexicon-offline-state", "installed", timeout=60000)

    # Simulate a corrupted stored record (wrong length / damaged gzip).
    page.evaluate(
        """() => (async () => {
          const db = window.BHFOfflineDB;
          const record = await window.BHFLexiconOfflinePack.readStoredPack();
          const damaged = record.payload.slice(0, 64);
          await db.put("lexiconPack", {
            ...record,
            bytes: damaged.byteLength,
            payload: damaged,
          });
        })()"""
    )
    offline = page.context
    offline.set_offline(True)
    try:
        result = page.evaluate(
            """async () => {
              try {
                await window.BHFLexiconOfflinePack.handleRequest("/api/lexicon/search?q=G3056", {method: "GET"});
                return {error: null};
              } catch (error) {
                return {code: error.code, message: error.message};
              }
            }"""
        )
        assert result["code"] == "corrupted_pack"
        assert "corrupted" in result["message"].lower()
        assert page.evaluate(
            "() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r || null)"
        ) is None
        assert page.evaluate(
            "() => window.BHFOfflineDB.get('metadata', 'pack:lexicon').then((r) => r || null)"
        ) is None
        refreshed = page.evaluate("() => window.BHFLexiconOfflinePack.refresh({fetchManifest: false})")
        assert refreshed["installed"] is False
    finally:
        offline.set_offline(False)

    # The user can recover by explicitly installing again.
    page.evaluate("() => window.BHFLexiconOfflinePack.refresh({fetchManifest: true})")
    expect(install).to_be_visible()
    install.click()
    expect(manager).to_have_attribute("data-lexicon-offline-state", "installed", timeout=60000)
    recovered = page.evaluate(
        "() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r && r.sha256)"
    )
    assert recovered == PACK_SHA256


def test_lx6_concurrent_tabs_share_install_state_and_stale_update_is_safe(
    page, public_app_base_url
):
    open_home(page, public_app_base_url)
    _open_settings(page)
    manager = page.locator("[data-lexicon-offline-manager]")
    install = manager.locator('[data-testid="lexicon-offline-install"]')
    expect(install).to_be_enabled()

    second = page.context.new_page()
    second.set_default_timeout(30000)
    try:
        second.goto(f"{public_app_base_url}/", wait_until="load")
        second.wait_for_selector('html[data-reader-ready="true"]', state="attached")
        second.locator('[data-testid="reader-controls-trigger"]').click()
        second_manager = second.locator("[data-lexicon-offline-manager]")
        expect(second_manager).to_be_visible()
        second.wait_for_function(
            "() => document.querySelector('[data-lexicon-offline-manager]')?.dataset.lexiconOfflineState"
        )
        expect(second_manager).to_have_attribute("data-lexicon-offline-installed", "false")

        install.click()
        expect(manager).to_have_attribute("data-lexicon-offline-state", "installed", timeout=60000)
        # The second tab receives the explicit cross-tab status notification and
        # updates without triggering an auto-install or a notification loop.
        expect(second_manager).to_have_attribute(
            "data-lexicon-offline-installed", "true", timeout=15000
        )
        expect(second_manager).to_have_attribute("data-lexicon-offline-version", PACK_VERSION)
        expect(
            second_manager.locator('[data-testid="lexicon-offline-remove"]')
        ).to_be_visible()

        # A second tab clicking install while already installed is a no-op that
        # keeps the same verified pack.
        second_manager.locator('[data-testid="lexicon-offline-install"]').evaluate(
            "button => button.click()"
        )
        page.wait_for_timeout(500)
        assert page.evaluate(
            "() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r && r.sha256)"
        ) == PACK_SHA256
        assert second.evaluate(
            "() => window.BHFLexiconOfflinePack.readStoredPack().then((r) => r && r.sha256)"
        ) == PACK_SHA256

        # Removing in the second tab updates the first tab as well.
        second_manager.locator('[data-testid="lexicon-offline-remove"]').click()
        expect(second_manager).to_have_attribute(
            "data-lexicon-offline-installed", "false", timeout=30000
        )
        expect(manager).to_have_attribute(
            "data-lexicon-offline-installed", "false", timeout=15000
        )
    finally:
        second.close()


def test_lx6_installed_pack_offline_search_study_alignment_zero_network_and_performance(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    # Explicit install (the UI install flow is covered by the settings tests).
    installed = page.evaluate("() => window.BHFLexiconOfflinePack.install()")
    assert installed["installed"] is True
    assert installed["installedVersion"] == PACK_VERSION

    # Online requests still use the server and keep LX5 depth; installing the
    # pack must not replace online scholarly data with offline data.
    online_requests: list[str] = []
    page.on("request", lambda request: online_requests.append(request.url))
    select_passage(page, "John", 1)
    _select_verse(page, 1)
    _open_word_study(page)
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
        has_text="λόγος"
    ).first
    expect(choice).to_be_visible(timeout=30000)
    choice.click()
    result = panel.locator("[data-deterministic-study-result]")
    expect(result).to_be_visible(timeout=30000)
    expect(result).to_contain_text("λόγος")
    expect(result).to_contain_text("G3056")
    assert any("/api/study/actions" in url for url in online_requests)

    # Go offline. Browser navigator.onLine becomes false and no network request
    # may be made for installed lexical functionality.
    page.context.set_offline(True)
    offline_requests: list[str] = []
    page.on("request", lambda request: offline_requests.append(request.url))
    assert page.evaluate("() => navigator.onLine") is False

    # Offline Word Study from a fresh reader action. The reader still has the
    # John 1:1 word selection, so the offline engine resolves it directly.
    _open_word_study(page)
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    offline_result = panel.locator("[data-deterministic-study-result]")
    expect(offline_result).to_be_visible(timeout=30000)
    expect(offline_result).to_contain_text("λόγος")
    expect(offline_result).to_contain_text("G3056")
    expect(offline_result).to_contain_text("Grammar in plain language")
    expect(offline_result).to_contain_text("noun")
    expect(offline_result.locator('[data-testid="word-study-contextual-sense"]')).to_contain_text(
        "Divine Word or Logos"
    )
    depth = offline_result.locator(".word-study-depth")
    expect(depth).to_have_attribute("data-depth-status", "expanded")
    expect(depth).to_contain_text("Expanded lexical data")
    senses = depth.locator('[data-depth-section="expanded-senses"]')
    senses.locator(":scope > summary").click()
    expect(senses).to_contain_text("Of that by which the inward thought is expressed")
    expect(senses).to_contain_text("TBESG")
    capture_screenshot(page, artifacts_dir / "lx6-offline-word-study-desktop.png")

    # Open lexical entry offline, then run search and concordance offline.
    offline_result.locator('[data-testid="word-study-open-entry"]').click()
    entry = panel.locator('[data-testid="lexicon-entry-detail"]')
    expect(entry).to_be_visible(timeout=30000)
    expect(entry).to_contain_text("G3056")
    expect(entry).to_contain_text("λόγος")
    expect(entry.locator("[data-lexicon-expanded-depth]")).to_have_attribute(
        "data-depth-status", "expanded"
    )

    search_input = page.locator('[data-testid="lexicon-search-input"]')
    expect(search_input).to_be_visible(timeout=30000)
    page.locator('[data-testid="lexicon-language-filter"]').select_option("all")
    search_input.fill("H2617")
    page.locator('[data-testid="lexicon-search-button"]').click()
    lexicon_result = page.locator("[data-lexicon-result]").first
    expect(lexicon_result).to_be_visible(timeout=30000)
    expect(lexicon_result).to_contain_text("H2617")
    expect(lexicon_result).to_contain_text("חֶסֶד")

    search_input.fill("G3056")
    page.locator('[data-testid="lexicon-search-button"]').click()
    greek_result = page.locator("[data-lexicon-result]").first
    expect(greek_result).to_be_visible(timeout=30000)
    expect(greek_result).to_contain_text("G3056")
    expect(greek_result).to_contain_text("λόγος")
    greek_result.locator('[data-testid="lexicon-open-entry"]').click()
    greek_entry = page.locator('[data-testid="lexicon-entry-detail"]')
    expect(greek_entry).to_be_visible(timeout=30000)
    expect(greek_entry).to_contain_text("G3056")
    expect(greek_entry).to_contain_text("λόγος")

    # Concordance (paginated occurrences) offline.
    concordance_button = greek_entry.locator('[data-testid="lexicon-entry-concordance-button"]')
    expect(concordance_button).to_be_visible(timeout=30000)
    concordance_button.click()
    concordance_region = page.locator("[data-lexicon-concordance-region]")
    expect(concordance_region).to_be_visible(timeout=30000)
    expect(concordance_region.locator("[data-lexicon-concordance-list]")).to_contain_text(
        "G3056"
    )
    expect(concordance_region.locator("[data-lexicon-concordance-pagination]")).to_be_visible()
    next_page = concordance_region.locator("[data-lexicon-concordance-next]")
    expect(next_page).to_be_enabled()
    next_page.click()
    expect(concordance_region.locator("[data-lexicon-concordance-page-status]")).to_contain_text(
        "Page 2"
    )

    # Offline translation-independent alignment: selection text stays local,
    # and candidate ranking runs entirely in the browser.
    search_input.fill("")
    _select_text_in_active_verse(page, "Word", verse=1)
    _open_word_study(page)
    alignment = panel.locator("[data-alignment-result]").first
    expect(alignment).to_be_visible(timeout=30000)
    expect(alignment).to_contain_text("G3056")
    expect(alignment).to_contain_text("λόγος")
    capture_screenshot(page, artifacts_dir / "lx6-offline-alignment-desktop.png")

    # Client-side alignment performance on a 30+ token verse.
    performance = page.evaluate(
        """() => (async () => {
          const engine = await window.BHFLexiconOfflinePack.getEngine();
          const payload = engine.verseTokens("Revelation", 20, 4);
          const alignmentApi = window.BHFLexiconAlignment;
          const text = "And they lived and reigned with Christ a thousand years.";
          const samples = [];
          for (let i = 0; i < 12; i += 1) {
            const start = performance.now();
            alignmentApi.candidateTokensForSelection({
              tokens: payload.tokens || [],
              translationText: text,
              selectionText: "reigned",
              translationId: "asv",
            });
            samples.push(performance.now() - start);
          }
          samples.shift();
          samples.sort((a, b) => a - b);
          return {
            tokenCount: payload.token_count,
            medianMs: samples[Math.floor(samples.length / 2)],
            maxMs: samples[samples.length - 1],
          };
        })()"""
    )
    assert performance["tokenCount"] >= 30
    assert performance["maxMs"] < 100, performance

    assert offline_requests == [], offline_requests
    assert page.evaluate("() => navigator.onLine") is False
    page.context.set_offline(False)


def test_lx6_mobile_accessibility_and_screenshot_matrix(
    page, public_app_base_url, artifacts_dir
):
    open_home(page, public_app_base_url)
    page.evaluate("() => window.BHFLexiconOfflinePack.install()")

    for width in (320, 375, 390, 430, 768, 1440):
        set_viewport(page, width, 900, width < 768)
        # Open the Word Study flow fresh at each width so responsive layout
        # transitions do not reuse a different workspace tab.
        open_home(page, public_app_base_url)
        select_passage(page, "Psalms", 23)
        _select_verse(page, 6)
        _open_word_study(page)
        panel = page.locator("#lexicon-panel")
        expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
        result = panel.locator("[data-deterministic-study-result]")
        page.wait_for_function(
            """() => {
              const panel = document.querySelector("#lexicon-panel");
              if (!panel) return false;
              const result = panel.querySelector("[data-deterministic-study-result]");
              const choice = panel.querySelector('[data-testid="word-study-token-choice"]');
              return Boolean((result && result.offsetParent !== null) || (choice && choice.offsetParent !== null));
            }"""
        )
        choice = panel.locator('[data-testid="word-study-token-choice"]').filter(
            has_text="חֶסֶד"
        ).first
        if choice.count() == 0:
            choice = panel.locator('[data-testid="word-study-token-choice"]').first
        if choice.count() and choice.is_visible():
            choice.click()
        expect(result).to_be_visible(timeout=30000)
        page.wait_for_timeout(150)

        overflow = page.evaluate(
            "() => ({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})"
        )
        assert overflow["scrollWidth"] <= overflow["innerWidth"] + 1, (width, overflow)
        # No interactive control in the open lexicon panel is smaller than 44px.
        small_targets = page.evaluate(
            """() => {
              const panel = document.querySelector("#lexicon-panel");
              if (!panel) return [];
              return Array.from(panel.querySelectorAll("button, summary, input, select"))
                .filter((element) => {
                  const rect = element.getBoundingClientRect();
                  if (!rect.width || !rect.height) return false;
                  if (element.closest("[hidden]") || element.hidden) return false;
                  return rect.width < 44 || rect.height < 44;
                })
                .map((element) => ({
                  tag: element.tagName,
                  text: (element.textContent || element.getAttribute("aria-label") || "").trim().slice(0, 60),
                  width: element.getBoundingClientRect().width,
                  height: element.getBoundingClientRect().height,
                }));
            }"""
        )
        assert small_targets == [], (width, small_targets)
        # Close control on mobile stays in normal flow, not over grammar text.
        if width < 768:
            close_button = panel.locator('[data-testid="mobile-answer-close"]').first
            if close_button.count() and close_button.is_visible():
                style = close_button.evaluate(
                    "el => { const s = getComputedStyle(el); const r = el.getBoundingClientRect(); return {position: s.position, width: r.width, height: r.height}; }"
                )
                assert style["position"] != "sticky"
                assert style["width"] >= 44 and style["height"] >= 44
        set_theme(page, "light")
        capture_screenshot(
            page, artifacts_dir / f"lx6-word-study-{width}.png"
        )
        set_theme(page, "dark")
        page.wait_for_timeout(50)
        capture_screenshot(
            page, artifacts_dir / f"lx6-word-study-{width}-dark.png"
        )
        set_theme(page, "light")

    # Settings manager at mobile width: controls remain reachable, no overflow,
    # accessible names present, and target sizes >= 44px.
    for width in (320, 390, 1440):
        set_viewport(page, width, 900, width < 768)
        page.wait_for_timeout(200)
        close_companion = page.locator('[data-companion-state-control="closed"]')
        if close_companion.is_visible():
            close_companion.click()
            page.wait_for_timeout(100)
        if page.locator("#reader-controls-sheet").is_visible():
            page.locator("[data-reader-controls-close]").click()
        page.evaluate(
            """() => {
              const root = document.scrollingElement || document.documentElement;
              if (root) root.scrollTop = 0;
              window.scrollTo(0, 0);
              window.dispatchEvent(new Event("scroll"));
            }"""
        )
        page.wait_for_timeout(200)
        _open_settings(page)
        manager = page.locator("[data-lexicon-offline-manager]")
        expect(manager).to_be_visible()
        overflow = page.evaluate(
            "() => ({scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth})"
        )
        assert overflow["scrollWidth"] <= overflow["innerWidth"] + 1, (width, overflow)
        sizes = manager.locator("button:visible").evaluate_all(
            "buttons => buttons.map(b => ({text: b.textContent.trim(), width: b.getBoundingClientRect().width, height: b.getBoundingClientRect().height}))"
        )
        for size in sizes:
            assert size["width"] >= 44 and size["height"] >= 44, (width, size)
        expect(manager.locator('[data-testid="lexicon-offline-install"]')).to_have_attribute(
            "aria-describedby", "lexicon-offline-privacy"
        )
        expect(manager.locator('[data-lexicon-offline-remove]')).to_be_visible()
        capture_screenshot(page, artifacts_dir / f"lx6-settings-{width}.png")
        page.locator("[data-reader-controls-close]").click()
        expect(page.locator("#reader-controls-sheet")).to_be_hidden()
