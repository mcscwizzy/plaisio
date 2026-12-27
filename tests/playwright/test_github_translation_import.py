from __future__ import annotations

import time

import pytest

from tests.playwright.support import open_home, set_viewport


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]

REPOSITORY_URL = "https://github.com/Beblia/Holy-Bible-XML-Format"
REVISION = "61622da8959f66266a977e50effd9534e9093384"
DISCLAIMER = (
    "PLAISIO supports XML imports but does not endorse, host, distribute, or provide "
    "support for third-party translation resources; users are responsible for obtaining "
    "translations lawfully."
)
CONFIRMATION = "I confirm that I have the right to use the translation I import on this device."
FOOTER = "Imported translations are stored on this device only."
RAW_PATTERN = "https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/**"
SYNTHETIC_MARKER = "Synthetic public-domain test verse for offline reading."


def _pinned_url(filename: str) -> str:
    return f"https://raw.githubusercontent.com/Beblia/Holy-Bible-XML-Format/{REVISION}/{filename}"


def _synthetic_bible_xml() -> str:
    """Build a synthetic 66-book XML fixture with no copyrighted translation text."""

    parts = [
        '\ufeff<?xml version="1.0" encoding="UTF-8"?>',
        '<bible translation="English BSB (synthetic test fixture)" status="Test fixture; Public Domain">',
        '<testament name="Old">',
    ]
    for book in range(1, 67):
        parts.append(f'<book number="{book}">')
        parts.append('<chapter number="1">')
        for verse in range(1, 471):
            text = SYNTHETIC_MARKER if (book == 43 and verse == 1) else "Synthetic test text."
            parts.append(f'<verse number="{verse}">{text}</verse>')
        parts.append("</chapter>")
        parts.append("</book>")
    parts.append("</testament>")
    parts.append("</bible>")
    return "".join(parts)


SYNTHETIC_XML = _synthetic_bible_xml()


def _open_import_dialog(page):
    page.locator('[data-testid="translation-import-button"]').click()
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    return dialog


def _wait_for_catalog(page):
    page.wait_for_function(
        "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
    )


def _entry(page, translation_id: str):
    return page.locator(f'[data-github-translation-id="{translation_id}"]')


def test_import_bible_dialog_renders_github_catalog_disclaimer_and_search(page, public_app_base_url):
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)

    expect(dialog.locator("[data-translation-import-manual]")).to_be_visible()
    expect(dialog.get_by_role("heading", name="Import Your Own XML File")).to_be_visible()
    expect(dialog.get_by_role("heading", name="Import from GitHub")).to_be_visible()
    expect(dialog.locator("[data-translation-import-name]")).to_be_visible()
    expect(dialog.locator("[data-translation-import-file]")).to_be_attached()
    expect(dialog.locator("[data-translation-import-confirm]")).to_be_attached()
    expect(dialog.locator("[data-translation-import-manual] button[type='submit']")).to_be_visible()

    link = dialog.locator("[data-github-repository-link]")
    expect(link).to_have_attribute("href", REPOSITORY_URL)
    expect(link).to_have_attribute("target", "_blank")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    expect(dialog.locator(".translation-github-icon svg")).to_be_attached()
    expect(dialog.locator("[data-github-import-disclaimer]")).to_have_text(DISCLAIMER)
    expect(dialog.locator("[data-github-import-confirm]")).not_to_be_checked()
    expect(
        dialog.locator("[data-github-import-confirm]").locator("xpath=..")
    ).to_contain_text(CONFIRMATION)
    expect(dialog.locator("[data-github-import-footer]")).to_have_text(FOOTER)

    page.wait_for_function(
        "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
    )
    csb = _entry(page, "csb")
    expect(csb.locator("h4")).to_have_text("CSB — Christian Standard Bible")
    expect(csb.locator(".translation-github-meta")).to_have_text(
        "Source: GitHub · Third-party resource"
    )
    expect(csb).to_have_attribute("data-github-import-eligibility", "unverified")
    expect(csb.locator("[data-github-translation-unverified]")).to_have_count(0)
    expect(csb).not_to_contain_text("Unverified")
    expect(csb).not_to_contain_text("Direct import is not enabled")
    expect(csb.locator(".translation-github-copyright")).to_contain_text(
        "Holman Bible Publishers"
    )
    csb_button = csb.locator('button[data-github-translation-import="csb"]')
    expect(csb_button).to_be_visible()
    expect(csb_button).to_have_text("Import")
    expect(csb_button).to_be_disabled()
    expect(csb.locator("a")).to_have_attribute(
        "href",
        f"{REPOSITORY_URL}/blob/{REVISION}/EnglishCSBBible.xml",
    )

    bsb = _entry(page, "bsb")
    import_button = bsb.locator('button[data-github-translation-import="bsb"]')
    expect(import_button).to_be_visible()
    expect(import_button).to_be_disabled()
    expect(_entry(page, "asv").locator("[data-github-translation-installed='asv']")).to_be_visible()
    expect(_entry(page, "kjv").locator("[data-github-translation-installed='kjv']")).to_be_visible()
    assert dialog.locator("button[data-github-translation-import]").count() == 26

    confirm = dialog.locator("[data-github-import-confirm]")
    confirm.check()
    expect(import_button).to_be_enabled()
    expect(csb_button).to_be_enabled()
    confirm.uncheck()
    expect(import_button).to_be_disabled()
    expect(csb_button).to_be_disabled()

    search = dialog.get_by_label("Search translations")
    search.fill("ESV")
    expect(dialog.locator(".translation-github-entry")).to_have_count(1)
    expect(dialog.locator(".translation-github-entry h4")).to_have_text(
        "ESV — English Standard Version"
    )
    search.fill("no such translation")
    expect(dialog.locator("[data-github-import-empty]")).to_have_text(
        "No translations match your search."
    )
    expect(dialog.locator(".translation-github-entry")).to_have_count(0)
    search.fill("")
    expect(dialog.locator(".translation-github-entry")).to_have_count(28)

    # Keyboard navigation: confirmation -> search, Enter must not submit the manual form.
    confirm.focus()
    page.keyboard.press("Tab")
    expect(search).to_be_focused()
    page.keyboard.press("Enter")
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()

    # Mobile layout keeps the dialog inside the viewport with a scrollable list.
    # The desktop toolbar button is hidden at this width, so open the same dialog
    # through its existing click handler.
    set_viewport(page, 390, 844, True)
    page.evaluate(
        "() => document.querySelector('[data-testid=\"translation-import-button\"]').click()"
    )
    dialog = page.locator("[data-translation-import-dialog]")
    expect(dialog).to_be_visible()
    _wait_for_catalog(page)
    dialog_box = dialog.locator(".translation-selector").bounding_box()
    assert dialog_box is not None
    assert dialog_box["x"] >= 0
    assert dialog_box["width"] <= 390
    metrics = page.evaluate(
        """
        () => ({
          scrollWidth: document.documentElement.scrollWidth,
          clientWidth: document.documentElement.clientWidth,
          listClientHeight: document.querySelector('[data-github-import-list]').clientHeight,
          listScrollHeight: document.querySelector('[data-github-import-list]').scrollHeight,
        })
        """
    )
    assert metrics["scrollWidth"] <= metrics["clientWidth"], metrics
    assert metrics["listScrollHeight"] > metrics["listClientHeight"], metrics
    dialog.locator("[data-close-translation-import]").first.click()
    expect(dialog).to_be_hidden()


def test_direct_github_import_stores_provenance_handles_failures_and_can_be_removed(
    page, public_app_base_url
):
    malformed = '<bible translation="Darby"><book number="1"><chapter number="1"><verse number="1">broken'

    def handle_download(route):
        url = route.request.url
        headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
        }
        if url == _pinned_url("EnglishBereanBible.xml"):
            route.fulfill(status=200, headers=headers, body=SYNTHETIC_XML)
            return
        if url == _pinned_url("EnglishDarbyBible.xml"):
            route.fulfill(status=200, headers=headers, body=malformed)
            return
        if url == _pinned_url("EnglishYLTBible.xml"):
            route.fulfill(status=429, headers=headers, body="Too many requests")
            return
        if url == _pinned_url("EnglishTyndale1537Bible.xml"):
            route.abort("failed")
            return
        route.abort("failed")

    page.route(RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)

    dialog.locator("[data-github-import-confirm]").check()
    bsb_button = _entry(page, "bsb").locator(
        'button[data-github-translation-import="bsb"]'
    )
    expect(bsb_button).to_be_enabled()
    bsb_button.click()

    status = dialog.locator("[data-github-import-status]")
    status.wait_for(state="visible")
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    expect(status).to_have_attribute("data-tone", "success")
    expect(_entry(page, "bsb").locator("[data-github-translation-installed='bsb']")).to_be_visible()
    expect(
        _entry(page, "bsb").locator("button[data-github-translation-import]")
    ).to_have_count(0)

    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "bsb");
          const payload = record?.payload || {};
          const dataset = payload.dataset || {};
          const john = (dataset.books || []).find((book) => book.name === "John");
          const offlineChapter = await window.BHFOfflineDB.readApiResponse(
            "/api/bible/John/1?translation=bsb"
          );
          return {
            installation: payload.installation || {},
            translation: dataset.translation || {},
            bookCount: (dataset.books || []).length,
            john1: john?.chapters?.[0]?.verses?.[0]?.text || "",
            offlineVerse: offlineChapter?.verses?.[0]?.text || "",
          };
        }
        """
    )
    assert stored["installation"]["device_local"] is True
    assert stored["installation"]["third_party"] is True
    assert stored["installation"]["origin"] == "github_import"
    assert stored["installation"]["source_url"] == _pinned_url("EnglishBereanBible.xml")
    assert stored["installation"]["source_revision"] == REVISION
    assert stored["installation"]["repository_url"] == REPOSITORY_URL
    assert stored["translation"]["source_url"] == _pinned_url("EnglishBereanBible.xml")
    assert stored["translation"]["source_revision"] == REVISION
    assert stored["translation"]["third_party"] is True
    assert stored["translation"]["copyright"]
    assert stored["bookCount"] == 66
    assert stored["john1"] == SYNTHETIC_MARKER
    assert stored["offlineVerse"] == SYNTHETIC_MARKER

    expect(page.locator("[data-reader-translation]")).to_have_value("bsb")
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=SYNTHETIC_MARKER,
    )

    page.reload(wait_until="load")
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=SYNTHETIC_MARKER,
    )
    expect(page.locator("[data-reader-translation]")).to_have_value("bsb")

    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    expect(_entry(page, "bsb").locator("[data-github-translation-installed='bsb']")).to_be_visible()
    dialog.locator("[data-github-import-confirm]").check()

    _entry(page, "darby").locator('button[data-github-translation-import="darby"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('not well-formed')"
    )
    expect(dialog.locator("[data-github-import-status]")).to_have_attribute("data-tone", "error")

    _entry(page, "ylt").locator('button[data-github-translation-import="ylt"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('rate limiting')"
    )

    _entry(page, "tyn").locator('button[data-github-translation-import="tyn"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('Could not reach GitHub')"
    )
    missing = page.evaluate(
        """
        async () => {
          const results = {};
          for (const id of ["darby", "ylt", "tyn"]) {
            results[id] = Boolean(await window.BHFOfflineDB.get("translations", id));
          }
          return results;
        }
        """
    )
    assert missing == {"darby": False, "ylt": False, "tyn": False}
    dialog.locator("[data-close-translation-import]").first.click()
    expect(dialog).to_be_hidden()

    page.evaluate(
        "() => document.querySelector('[data-testid=\"reader-translation-manage-toggle\"]').click()"
    )
    selector = page.locator("[data-translation-selector]")
    expect(selector).to_be_visible()
    page.wait_for_selector('[data-translation-selector] [data-translation-remove="bsb"]')
    selector.locator('[data-translation-remove="bsb"]').click()
    page.wait_for_function(
        "() => !document.querySelector('[data-translation-selector] [data-translation-id=\"bsb\"]')"
    )
    removed = page.evaluate(
        """
        async () => ({
          dataset: Boolean(await window.BHFOfflineDB.get("translations", "bsb")),
          api: Boolean(await window.BHFOfflineDB.get(
            "apiResponses",
            "/api/translations/bsb/offline-data"
          )),
        })
        """
    )
    assert removed == {"dataset": False, "api": False}
    expect(page.locator("[data-reader-translation]")).not_to_have_value("bsb")
    selector.locator("[data-close-translation-selector]").click()


def test_unverified_source_import_uses_pinned_url_and_keeps_license_metadata(
    page, public_app_base_url
):
    requests = []

    def handle_download(route):
        requests.append(route.request.url)
        if route.request.url == _pinned_url("EnglishCSBBible.xml"):
            route.fulfill(
                status=200,
                headers={
                    "Content-Type": "text/plain; charset=utf-8",
                    "Access-Control-Allow-Origin": "*",
                },
                body=SYNTHETIC_XML,
            )
            return
        route.abort("failed")

    page.route(RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    csb = _entry(page, "csb")
    csb_button = csb.locator('button[data-github-translation-import="csb"]')
    expect(csb_button).to_be_disabled()
    dialog.locator("[data-github-import-confirm]").check()
    expect(csb_button).to_be_enabled()
    csb_button.click()

    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    expect(dialog.locator("[data-github-import-status]")).to_have_attribute(
        "data-tone", "success"
    )
    expect(csb.locator("[data-github-translation-installed='csb']")).to_be_visible()
    assert requests == [_pinned_url("EnglishCSBBible.xml")]

    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "csb");
          const payload = record?.payload || {};
          const dataset = payload.dataset || {};
          const offlineChapter = await window.BHFOfflineDB.readApiResponse(
            "/api/bible/John/1?translation=csb"
          );
          return {
            installation: payload.installation || {},
            translation: dataset.translation || {},
            offlineVerse: offlineChapter?.verses?.[0]?.text || "",
          };
        }
        """
    )
    assert stored["installation"]["device_local"] is True
    assert stored["installation"]["third_party"] is True
    assert stored["installation"]["origin"] == "github_import"
    assert stored["installation"]["source_url"] == _pinned_url("EnglishCSBBible.xml")
    assert stored["installation"]["source_revision"] == REVISION
    assert stored["installation"]["import_eligibility"] == "unverified"
    assert stored["translation"]["third_party"] is True
    assert stored["translation"]["source_url"] == _pinned_url("EnglishCSBBible.xml")
    assert stored["translation"]["source_revision"] == REVISION
    assert stored["translation"]["import_eligibility"] == "unverified"
    assert stored["translation"]["eligibility_reason"]
    assert "Holman Bible Publishers" in stored["translation"]["copyright"]
    assert "Holman Bible Publishers" in stored["translation"]["attribution"]
    assert "licensed" not in stored["translation"]["license"].lower()
    assert stored["offlineVerse"] == SYNTHETIC_MARKER
    expect(page.locator("[data-reader-translation]")).to_have_value("csb")


def test_direct_github_import_reports_storage_failure(page, public_app_base_url):
    def handle_download(route):
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Access-Control-Allow-Origin": "*",
            },
            body=SYNTHETIC_XML,
        )

    page.route(RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    dialog.locator("[data-github-import-confirm]").check()
    page.evaluate(
        """
        () => {
          window.BHFOfflineDB.cacheApiResponse = async () => {
            throw new DOMException("Quota exceeded", "QuotaExceededError");
          };
        }
        """
    )
    _entry(page, "bsb").locator('button[data-github-translation-import="bsb"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('not enough storage')"
    )
    expect(dialog.locator("[data-github-import-status]")).to_have_attribute("data-tone", "error")
    stored = page.evaluate(
        """
        async () => ({
          dataset: Boolean(await window.BHFOfflineDB.get("translations", "bsb")),
          api: Boolean(await window.BHFOfflineDB.get(
            "apiResponses",
            "/api/translations/bsb/offline-data"
          )),
        })
        """
    )
    assert stored == {"dataset": False, "api": False}
    expect(_entry(page, "bsb").locator('button[data-github-translation-import="bsb"]')).to_be_enabled()


def test_rapid_clicks_and_close_reopen_do_not_duplicate_or_delete_imports(
    page, public_app_base_url
):
    requests = []
    held = []

    def handle_download(route):
        requests.append(route.request.url)
        held.append(route)

    page.route(RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    dialog.locator("[data-github-import-confirm]").check()
    bsb_button = _entry(page, "bsb").locator('button[data-github-translation-import="bsb"]')
    expect(bsb_button).to_be_enabled()

    page.evaluate(
        """
        () => {
          const button = document.querySelector(
            '[data-github-translation-id="bsb"] button[data-github-translation-import="bsb"]'
          );
          const fire = () => button.dispatchEvent(
            new MouseEvent("click", {bubbles: true, cancelable: true})
          );
          fire();
          fire();
        }
        """
    )
    deadline = time.time() + 10
    while not requests and time.time() < deadline:
        page.wait_for_timeout(50)
    assert requests == [_pinned_url("EnglishBereanBible.xml")]
    assert dialog.get_attribute("data-github-import-busy") == "true"
    expect(bsb_button).to_be_disabled()

    # Close during the download: the request is aborted and no record is written.
    dialog.locator("[data-close-translation-import]").first.click()
    expect(dialog).to_be_hidden()
    for route in held:
        try:
            route.abort("failed")
        except Exception:
            pass
    page.wait_for_function(
        "() => document.querySelector('[data-translation-import-dialog]')?.dataset.githubImportBusy !== 'true'"
    )
    stored = page.evaluate(
        """
        async () => ({
          dataset: Boolean(await window.BHFOfflineDB.get("translations", "bsb")),
          api: Boolean(await window.BHFOfflineDB.get(
            "apiResponses",
            "/api/translations/bsb/offline-data"
          )),
        })
        """
    )
    assert stored == {"dataset": False, "api": False}

    # Reopen and import once. A held response can then complete normally.
    held.clear()
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    dialog.locator("[data-github-import-confirm]").check()
    _entry(page, "bsb").locator('button[data-github-translation-import="bsb"]').click()
    deadline = time.time() + 10
    while not held and time.time() < deadline:
        page.wait_for_timeout(50)
    assert len(requests) == 2
    held[0].fulfill(
        status=200,
        headers={
            "Content-Type": "text/plain; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
        },
        body=SYNTHETIC_XML,
    )
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "bsb");
          return {
            record: Boolean(record),
            token: record?.payload?.installation?.import_token || "",
            api: Boolean(await window.BHFOfflineDB.get(
              "apiResponses",
              "/api/translations/bsb/offline-data"
            )),
          };
        }
        """
    )
    assert stored["record"] is True
    assert stored["api"] is True
    assert stored["token"]


def test_multi_tab_import_lock_blocks_a_second_concurrent_download(
    chromium_browser, public_app_base_url
):
    context = chromium_browser.new_context(viewport={"width": 1280, "height": 900})
    page_one = context.new_page()
    page_two = context.new_page()
    page_one.set_default_timeout(30000)
    page_two.set_default_timeout(30000)
    requests = []
    held = []

    def hold_first(route):
        requests.append(route.request.url)
        held.append(route)

    def reject_second(route):
        requests.append(f"unexpected:{route.request.url}")
        route.abort("failed")

    page_one.route(RAW_PATTERN, hold_first)
    page_two.route(RAW_PATTERN, reject_second)
    try:
        open_home(page_one, public_app_base_url)
        dialog_one = _open_import_dialog(page_one)
        _wait_for_catalog(page_one)
        dialog_one.locator("[data-github-import-confirm]").check()
        _entry(page_one, "bsb").locator(
            'button[data-github-translation-import="bsb"]'
        ).click()
        deadline = time.time() + 10
        while not held and time.time() < deadline:
            page_one.wait_for_timeout(50)
        assert requests == [_pinned_url("EnglishBereanBible.xml")]

        open_home(page_two, public_app_base_url)
        dialog_two = _open_import_dialog(page_two)
        _wait_for_catalog(page_two)
        dialog_two.locator("[data-github-import-confirm]").check()
        _entry(page_two, "bsb").locator(
            'button[data-github-translation-import="bsb"]'
        ).click()
        page_two.wait_for_function(
            "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('another tab')"
        )
        assert requests == [_pinned_url("EnglishBereanBible.xml")]
        expect(dialog_two.locator("[data-github-import-status]")).to_have_attribute(
            "data-tone", "error"
        )

        held[0].fulfill(
            status=200,
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Access-Control-Allow-Origin": "*",
            },
            body=SYNTHETIC_XML,
        )
        page_one.wait_for_function(
            "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
        )
        installed = page_two.evaluate(
            """
            async () => Boolean(await window.BHFOfflineDB.get("translations", "bsb"))
            """
        )
        assert installed is True
        assert requests == [_pinned_url("EnglishBereanBible.xml")]
    finally:
        for route in held:
            try:
                route.abort("failed")
            except Exception:
                pass
        context.close()


def test_imported_translation_reads_offline_and_stays_device_local(
    page, chromium_browser, public_app_base_url
):
    def handle_download(route):
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "text/plain; charset=utf-8",
                "Access-Control-Allow-Origin": "*",
            },
            body=SYNTHETIC_XML,
        )

    page.route(RAW_PATTERN, handle_download)
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)
    dialog.locator("[data-github-import-confirm]").check()
    _entry(page, "bsb").locator('button[data-github-translation-import="bsb"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-github-import-status]')?.textContent?.includes('was imported and is available')"
    )
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden")

    page.route("**/api/bible/**", lambda route: route.abort("failed"))
    page.reload(wait_until="load")
    page.wait_for_function(
        "marker => document.querySelector('#chapter-reader')?.textContent?.includes(marker)",
        arg=SYNTHETIC_MARKER,
    )
    expect(page.locator("[data-reader-translation]")).to_have_value("bsb")

    other_context = chromium_browser.new_context(
        viewport={"width": 1280, "height": 900},
    )
    other_page = other_context.new_page()
    other_page.set_default_timeout(30000)
    try:
        open_home(other_page, public_app_base_url)
        isolated = other_page.evaluate(
            """
            async () => ({
              record: Boolean(await window.BHFOfflineDB.get("translations", "bsb")),
              hasOption: Array.from(
                document.querySelector('[data-reader-translation]')?.options || []
              ).some((option) => option.value === "bsb"),
            })
            """
        )
        assert isolated == {"record": False, "hasOption": False}
        other_page.locator('[data-testid="translation-import-button"]').click()
        other_dialog = other_page.locator("[data-translation-import-dialog]")
        other_dialog.wait_for(state="visible")
        other_page.wait_for_function(
            "() => document.querySelectorAll('[data-github-import-list] .translation-github-entry').length === 28"
        )
        expect(
            other_dialog.locator('[data-github-translation-id="bsb"] [data-github-translation-installed]')
        ).to_have_count(0)
        expect(
            other_dialog.locator('button[data-github-translation-import="bsb"]')
        ).to_be_attached()
    finally:
        other_context.close()


def test_manual_xml_import_remains_device_local(page, public_app_base_url):
    manual_xml = """
    <XMLBIBLE biblename="Manual Test" language="en">
      <BIBLEBOOK bnumber="43" bname="John">
        <CHAPTER cnumber="1">
          <VERS vnumber="1">Manual import synthetic verse.</VERS>
        </CHAPTER>
      </BIBLEBOOK>
    </XMLBIBLE>
    """.strip()
    open_home(page, public_app_base_url)
    dialog = _open_import_dialog(page)
    _wait_for_catalog(page)

    dialog.locator("[data-translation-import-name]").fill("Manual Test Bible")
    dialog.locator("[data-translation-import-file]").set_input_files(
        {
            "name": "manual-test.xml",
            "mimeType": "application/xml",
            "buffer": manual_xml.encode("utf-8"),
        }
    )
    dialog.locator("[data-translation-import-confirm]").check()
    dialog.locator("[data-translation-import-manual] button[type='submit']").click()
    expect(dialog).to_be_hidden()

    page.wait_for_function(
        "() => document.querySelector('#chapter-reader')?.textContent?.includes('Manual import synthetic verse.')"
    )
    expect(page.locator("[data-reader-translation]")).to_have_value("manual-test-bible")
    stored = page.evaluate(
        """
        async () => {
          const record = await window.BHFOfflineDB.get("translations", "manual-test-bible");
          const payload = record?.payload || {};
          return {
            installation: payload.installation || {},
            translation: payload.dataset?.translation || {},
          };
        }
        """
    )
    assert stored["installation"]["device_local"] is True
    assert not stored["installation"].get("third_party")
    assert stored["translation"]["source"] == "manual-test.xml"
    assert stored["translation"]["license"] == (
        "User imported local XML; This file comes from the user"
    )
