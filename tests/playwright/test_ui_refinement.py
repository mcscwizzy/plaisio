from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.playwright.support import (
    DEFAULT_RESEARCH_TIMEOUT_MS,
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

WIDTHS = (320, 375, 390, 430, 768, 1024, 1440)

SEED_PERSONAL_STUDY = """
async () => {
  const db = window.BHFOfflineDB;
  const wait = () => new Promise((resolve) => setTimeout(resolve, 30));
  await db.upsertOfflineNote({
    id: "demo-note-standalone",
    book: null,
    chapter: null,
    start_verse: null,
    end_verse: null,
    selected_text: "",
    body: "Standalone reflection: keep a short journal this week.",
    canonical_object_ids: [],
  });
  await wait();
  await db.upsertOfflineNote({
    id: "demo-note-word",
    book: "John",
    chapter: 1,
    start_verse: 1,
    end_verse: 1,
    selected_text: "In the beginning was the Word",
    body: "John opens by grounding the Word before creation.",
    canonical_object_ids: [],
  });
  await wait();
  await db.upsertOfflineNote({
    id: "demo-note-hear",
    book: "John",
    chapter: 1,
    start_verse: 14,
    end_verse: 14,
    selected_text: "And the Word was made flesh",
    body: ["Highlight — What passage stands out?", "", "Explain — The Word takes on flesh.", "", "Apply — God draws near.", "", "Respond — Worship."].join(String.fromCharCode(10)),
    canonical_object_ids: [],
  });
  await db.upsertOfflineHighlight({
    id: "demo-highlight",
    book: "John",
    chapter: 1,
    start_verse: 1,
    end_verse: 1,
    selected_text: "In the beginning was the Word, and the Word was with God",
    color: "yellow",
  });
  await db.upsertOfflineSavedStudy({
    id: "demo-saved",
    book: "John",
    chapter: 1,
    start_verse: 1,
    end_verse: 1,
    selected_text: "In the beginning was the Word",
    study_type: "passage",
    title: "John 1:1",
  });
}
"""


def _open_settings(page) -> None:
    page.locator('[data-testid="reader-controls-trigger"]').click()
    page.wait_for_function(
        "() => document.querySelector('#reader-controls-sheet')?.open === true"
    )
    wait_for_panel_animations_idle(page)


def _close_settings(page) -> None:
    page.locator("[data-reader-controls-close]").click()
    page.wait_for_function(
        "() => document.querySelector('#reader-controls-sheet')?.open === false"
    )


def _open_my_study(page) -> None:
    page.locator('[data-testid="app-dock-notes"]').click()
    page.wait_for_function("() => document.body.dataset.appSection === 'notes'")
    wait_for_panel_animations_idle(page)


def _seed_personal_study(page) -> None:
    page.evaluate(SEED_PERSONAL_STUDY)


def _note_ids(page) -> list[str]:
    return page.evaluate(
        """async () => {
          const records = await window.BHFOfflineDB.list("notes");
          return records.map((record) => record.id).sort();
        }"""
    )


def _write_snapshot_file(tmp_path: Path, name: str, payload) -> str:
    path = tmp_path / name
    if isinstance(payload, str):
        path.write_text(payload, encoding="utf-8")
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _parse_download_json(download) -> dict:
    path = download.path()
    return json.loads(Path(path).read_text(encoding="utf-8"))


def test_settings_sections_guide_persistence_and_accessibility(
    page, explorer_app_base_url
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, explorer_app_base_url)
    _open_settings(page)

    headings = page.evaluate(
        """() => Array.from(document.querySelectorAll("[data-settings-section]"))
          .map((section) => section.querySelector("h3")?.textContent?.trim() || "")"""
    )
    assert headings == [
        "Reading & Appearance",
        "Study & Research",
        "Bible Translations",
        "Offline & Storage",
        "Data & Backup",
        "Help & About",
        "Advanced",
    ]
    for selector in (
        '[data-testid="mobile-reader-appearance"]',
        '[data-testid="mobile-theme-toggle"]',
        '[data-testid="mobile-reader-mode-toggle"]',
        '[data-testid="companion-auto-open-toggle"]',
        '[data-testid="companion-text-size-toggle"]',
        '[data-testid="library-manage-translations"]',
        '[data-testid="library-import-bible"]',
        '[data-testid="pwa-install"]',
        '[data-testid="pwa-update"]',
        '[data-testid="offline-storage"]',
        '[data-testid="offline-readiness"]',
        '[data-testid="offline-clear-caches"]',
        '[data-testid="offline-snapshot-export"]',
        '[data-testid="offline-snapshot-import"]',
        '[data-testid="offline-pack-study"]',
        '[data-testid="offline-pack-maps"]',
        '[data-testid="offline-pack-sources"]',
        '[data-testid="offline-pack-podcast-research"]',
        '[data-testid="lexicon-offline-manager"]',
        '[data-testid="study-vault-export"]',
        '[data-testid="study-vault-import"]',
        '[data-testid="backup-location"]',
        '[data-testid="backup-reconnect"]',
    ):
        expect(page.locator(selector)).to_be_attached()
    expect(page.locator('[data-backup-destination]')).to_be_attached()
    expect(page.locator('[data-local-storage-status]')).to_be_attached()
    expect(page.locator('[data-auto-backup-status]')).to_be_attached()
    expect(page.locator('[data-backup-pending-status]')).to_be_attached()
    expect(page.locator('[data-backup-encryption-status]')).to_be_attached()
    expect(page.locator("#data-protection-dialog")).to_be_attached()
    expect(page.locator("#lexicon-offline-privacy")).to_be_attached()

    # Theme persists in storage and the control status reflects the stored value.
    page.locator('[data-testid="mobile-theme-toggle"]').click()
    page.wait_for_function(
        "() => document.querySelector('#reader-controls-sheet')?.open === false"
    )
    page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'")
    assert page.evaluate("() => localStorage.getItem('bhf-theme')") == "dark"
    _open_settings(page)
    expect(
        page.locator('[data-testid="mobile-theme-toggle"] [data-control-status]')
    ).to_contain_text("Dark")
    _close_settings(page)
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    # Isolated test mode forces the light theme on reload; the stored preference remains.
    assert page.evaluate("() => localStorage.getItem('bhf-theme')") == "dark"
    page.evaluate("() => localStorage.setItem('bhf-theme', 'light')")

    # Study preferences persist and are reflected in the companion.
    _open_settings(page)
    auto_toggle = page.locator('[data-testid="companion-auto-open-toggle"]')
    expect(auto_toggle).to_have_attribute("aria-pressed", "true")
    auto_toggle.click()
    expect(auto_toggle).to_have_attribute("aria-pressed", "false")
    assert page.evaluate("() => localStorage.getItem('bhf-companion-auto-open')") == "false"
    auto_toggle.click()
    expect(auto_toggle).to_have_attribute("aria-pressed", "true")
    assert page.evaluate("() => localStorage.getItem('bhf-companion-auto-open')") == "true"
    text_toggle = page.locator('[data-testid="companion-text-size-toggle"]')
    text_toggle.click()
    expect(text_toggle).to_have_attribute("aria-pressed", "true")
    page.wait_for_function(
        "() => document.documentElement.dataset.companionTextSize === 'large'"
    )
    assert page.evaluate("() => localStorage.getItem('bhf-companion-text-size')") == "large"
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    page.wait_for_function(
        "() => document.documentElement.dataset.companionTextSize === 'large'"
    )
    _open_settings(page)
    expect(page.locator('[data-testid="companion-text-size-toggle"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    page.locator('[data-testid="companion-text-size-toggle"]').click()
    page.wait_for_function(
        "() => document.documentElement.dataset.companionTextSize !== 'large'"
    )

    # Built-in guide opens from Settings, jumps between topics, and restores focus.
    guide_trigger = page.locator('[data-testid="settings-user-guide"]')
    guide_trigger.click()
    guide = page.locator("#plaisio-guide-dialog")
    expect(guide).to_have_attribute("aria-labelledby", "plaisio-guide-title")
    page.wait_for_function(
        "() => document.querySelector('#plaisio-guide-dialog')?.open === true"
    )
    expect(guide.locator("details[data-guide-section]")).to_have_count(16)
    expect(page.locator("#plaisio-guide-title")).to_have_text("How to Use PLAISIO")
    expect(guide.locator("details[data-guide-section]").first).to_have_attribute(
        "open", ""
    )
    guide.locator("[data-guide-jump]").filter(has_text="Data & Backup").click()
    expect(guide.locator('details[data-guide-section="backup"]')).to_have_attribute(
        "open", ""
    )
    expect(guide.locator('details[data-guide-section="backup"]')).to_be_in_viewport()
    page.locator("[data-guide-close]").click()
    page.wait_for_function(
        "() => document.querySelector('#plaisio-guide-dialog')?.open !== true"
    )
    assert page.evaluate("() => document.activeElement?.dataset?.testid") == "settings-user-guide"
    _close_settings(page)


def test_supported_widths_keep_layout_controls_accessible_and_inside_viewport(
    page, explorer_app_base_url
):
    for width in WIDTHS:
        set_viewport(page, width, 920, width <= 430)
        open_home(page, explorer_app_base_url)
        _open_settings(page)
        overflow = page.evaluate(
            """() => Array.from(document.querySelectorAll(
              "#reader-controls-sheet .reader-controls-sheet-panel, \
               #reader-controls-sheet .reader-settings-group, \
               #reader-controls-sheet .offline-readiness-details"
            )).filter((el) => el.scrollWidth > el.clientWidth + 1)
               .map((el) => el.className)"""
        )
        assert overflow == [], f"settings overflow at {width}px: {overflow}"
        assert page.evaluate(
            "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"
        )
        page.locator('[data-testid="settings-user-guide"]').click()
        page.wait_for_function(
            "() => document.querySelector('#plaisio-guide-dialog')?.open === true"
        )
        guide_overflow = page.evaluate(
            """() => {
              const panel = document.querySelector("#plaisio-guide-dialog .plaisio-guide-panel");
              const body = document.querySelector("#plaisio-guide-dialog .plaisio-guide-body");
              return {
                document: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
                panel: !!panel && panel.scrollWidth > panel.clientWidth + 1,
                body: !!body && body.scrollWidth > body.clientWidth + 1,
              };
            }"""
        )
        assert guide_overflow == {
            "document": False,
            "panel": False,
            "body": False,
        }, f"guide overflow at {width}px: {guide_overflow}"
        page.locator("[data-guide-close]").click()
        page.wait_for_function(
            "() => document.querySelector('#plaisio-guide-dialog')?.open !== true"
        )
        _close_settings(page)

        _open_my_study(page)
        page.locator('[data-testid="my-study-nav-notes"]').click()
        expect(page.locator("#notes-list")).to_be_visible()
        study_overflow = page.evaluate(
            """() => {
              const subnav = document.querySelector(".my-study-subnav");
              const pane = document.querySelector("#workspace-pane-notes");
              return {
                document: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
                subnav: !!subnav && subnav.scrollWidth > subnav.clientWidth + 1,
                pane: !!pane && pane.scrollWidth > pane.clientWidth + 1,
              };
            }"""
        )
        assert study_overflow == {
            "document": False,
            "subnav": False,
            "pane": False,
        }, f"My Study overflow at {width}px: {study_overflow}"
        if width <= 430:
            for selector in (
                '[data-testid="my-study-nav-notes"]',
                '[data-testid="my-study-nav-hear"]',
                '[data-testid="my-study-nav-highlights"]',
                '[data-testid="my-study-nav-saved"]',
                '[data-testid="new-note-panel-button"]',
            ):
                box = page.locator(selector).bounding_box()
                assert box is not None, f"{selector} has no box at {width}px"
                assert box["height"] >= 44, f"{selector} touch height {box['height']} at {width}px"


def test_my_study_navigation_note_editing_hear_and_scripture_return(
    page, explorer_app_base_url
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, explorer_app_base_url)
    select_passage(page, "John", 1)
    _seed_personal_study(page)
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    select_passage(page, "John", 1)

    _open_my_study(page)
    for section, label in (
        ("notes", "Notes"),
        ("hear", "HEAR Journals"),
        ("highlights", "Highlights"),
        ("saved", "Saved Passages"),
    ):
        button = page.locator(f'[data-testid="my-study-nav-{section}"]')
        expect(button).to_be_visible()
        expect(button).to_contain_text(label)

    page.locator('[data-testid="my-study-nav-notes"]').click()
    page.wait_for_selector("#notes-list .note-card")
    expect(page.locator("#notes-list .note-card")).to_have_count(3)
    expect(page.locator("#notes-list .note-card").first).to_have_attribute(
        "data-note-id", "demo-note-hear"
    )
    expect(
        page.locator('#notes-list .note-card[data-note-id="demo-note-hear"] .note-badge-hear')
    ).to_be_visible()

    page.select_option("[data-notes-filter]", "standalone")
    expect(page.locator("#notes-list .note-card")).to_have_count(1)
    expect(page.locator("#notes-list .note-card")).to_have_attribute(
        "data-note-id", "demo-note-standalone"
    )
    page.select_option("[data-notes-filter]", "all")
    expect(page.locator("#notes-list .note-card")).to_have_count(3)

    page.locator("#notes-search").fill("standalone")
    expect(page.locator("#notes-list .note-card")).to_have_count(1)
    page.locator("#notes-search").fill("")
    expect(page.locator("#notes-list .note-card")).to_have_count(3)

    page.select_option("[data-notes-sort]", "oldest")
    expect(page.locator("#notes-list .note-card")).to_have_count(3)
    page.select_option("[data-notes-sort]", "reference")
    expect(page.locator("#notes-list .note-card").first).to_have_attribute(
        "data-note-id", "demo-note-word"
    )
    expect(page.locator("#notes-list .note-card").last).to_have_attribute(
        "data-note-id", "demo-note-standalone"
    )
    page.select_option("[data-notes-sort]", "newest")
    expect(page.locator("#notes-list .note-card")).to_have_count(3)

    page.locator('[data-testid="my-study-nav-hear"]').click()
    page.wait_for_function(
        "() => document.querySelectorAll('#notes-list .note-card').length === 1"
    )
    expect(page.locator("#notes-list .note-card")).to_have_attribute(
        "data-note-id", "demo-note-hear"
    )
    expect(page.locator("#notes-heading")).to_contain_text("HEAR Journals")

    page.locator('[data-testid="my-study-nav-notes"]').click()
    expect(page.locator("#notes-list .note-card")).to_have_count(3)

    page.locator('[data-testid="new-note-panel-button"]').click()
    expect(page.locator("#note-editor")).to_be_visible()
    page.locator('[data-testid="note-textarea"]').fill("Playwright created note")
    page.locator('[data-testid="save-note-button"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-note-save-status]')?.textContent?.includes('Saved')"
    )
    expect(page.locator("#note-editor")).to_be_hidden()
    created_card = page.locator("#notes-list .note-card").filter(
        has_text="Playwright created note"
    )
    expect(created_card).to_have_count(1)
    note_id = created_card.get_attribute("data-note-id")
    assert note_id

    created_card.locator("button").filter(has_text="Edit").click()
    expect(page.locator("#note-editor")).to_be_visible()
    page.locator('[data-testid="note-textarea"]').fill("Playwright edited note")
    page.locator('[data-testid="save-note-button"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-note-save-status]')?.textContent?.includes('Saved')"
    )
    edited_card = page.locator(f'#notes-list .note-card[data-note-id="{note_id}"]')
    expect(edited_card).to_contain_text("Playwright edited note")
    expect(edited_card).not_to_contain_text("Playwright created note")
    assert _note_ids(page) == sorted(
        ["demo-note-hear", "demo-note-standalone", "demo-note-word", note_id]
    )

    # Direct return to Scripture from a note card.
    page.locator(
        '#notes-list .note-card[data-note-id="demo-note-word"] button'
    ).filter(has_text="Open in Scripture").click()
    page.wait_for_function("() => document.body.dataset.appSection === 'bible'")
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().book === 'John' && "
        "String(window.BHFStudySelection?.getState?.().chapter) === '1'"
    )

    _open_my_study(page)
    page.locator('[data-testid="my-study-nav-highlights"]').click()
    page.wait_for_selector("#highlights-list .highlight-card")
    expect(page.locator("#highlights-list .highlight-card")).to_have_count(1)
    expect(
        page.locator("#highlights-list .highlight-card button").filter(
            has_text="Open in Scripture"
        )
    ).to_be_visible()
    page.locator("#highlights-list .highlight-card button").filter(
        has_text="Open in Scripture"
    ).click()
    page.wait_for_function("() => document.body.dataset.appSection === 'bible'")

    _open_my_study(page)
    page.locator('[data-testid="my-study-nav-saved"]').click()
    page.wait_for_selector("#saved-studies-list .saved-study-card")
    expect(page.locator("#saved-studies-list .saved-study-card")).to_have_count(1)
    page.locator("#saved-studies-list .saved-study-card button").filter(
        has_text="Open in Scripture"
    ).click()
    page.wait_for_function("() => document.body.dataset.appSection === 'bible'")

    # Records survive reload with their original identifiers.
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    assert _note_ids(page) == sorted(
        ["demo-note-hear", "demo-note-standalone", "demo-note-word", note_id]
    )


def test_backup_restore_round_trip_merge_replace_and_invalid_rejection(
    page, explorer_app_base_url, tmp_path
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, explorer_app_base_url)
    select_passage(page, "John", 1)
    _seed_personal_study(page)
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")

    _open_settings(page)
    page.wait_for_function(
        "() => document.querySelector('[data-backup-count=\"notes\"]')?.textContent === '3'"
    )
    expect(page.locator('[data-backup-count="highlights"]')).to_have_text("1")
    expect(page.locator('[data-backup-count="savedStudies"]')).to_have_text("1")
    expect(page.locator('[data-backup-count="hearJournals"]')).to_have_text("1")
    expect(page.locator("[data-last-backup-status]")).to_contain_text(
        "No backup created yet"
    )

    # Readable JSON export is an explicit, unencrypted option with a privacy notice.
    page.locator("[data-settings-section='backup'] details summary").filter(
        has_text="Readable JSON backup (not encrypted)"
    ).click()
    with page.expect_download() as download_info:
        page.locator('[data-testid="backup-readable-export"]').click()
    download = download_info.value
    payload = _parse_download_json(download)
    assert payload["app"] == "bhf-bible-reader"
    assert payload["format"] == "plaisio-backup"
    assert payload["encrypted"] is False
    assert payload["schema_version"] == 3
    assert len(payload["stores"]["notes"]) == 3
    assert len(payload["stores"]["highlights"]) == 1
    assert len(payload["stores"]["savedStudies"]) == 1
    assert any(
        "Highlight — What passage stands out?" in note.get("body", "")
        for note in payload["stores"]["notes"]
    )
    backup_path = _write_snapshot_file(tmp_path, "valid-backup.json", payload)
    page.wait_for_function(
        "() => document.querySelector('[data-backup-status]')?.textContent?.includes('Readable JSON backup downloaded')"
    )
    expect(page.locator("[data-last-backup-status]")).not_to_contain_text(
        "No backup created yet"
    )
    stored_last = page.evaluate(
        "() => JSON.parse(localStorage.getItem('bhf-last-successful-backup'))"
    )
    assert stored_last["records"] >= 5
    expect(page.locator("[data-last-backup-status]")).to_contain_text("records")

    # Change the device after the backup: drop one backed-up record from the store
    # without a newer local deletion, then add a newer local note.
    page.evaluate(
        """async () => {
          const db = window.BHFOfflineDB;
          await db.remove("notes", "demo-note-word");
          await db.upsertOfflineNote({
            id: "local-after-backup",
            book: null,
            chapter: null,
            start_verse: null,
            end_verse: null,
            selected_text: "",
            body: "Local note after backup",
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            canonical_object_ids: [],
          });
        }"""
    )
    assert _note_ids(page) == ["demo-note-hear", "demo-note-standalone", "local-after-backup"]

    # Invalid backup is rejected before the dialog and changes nothing.
    before_invalid = _note_ids(page)
    invalid_path = _write_snapshot_file(
        tmp_path, "invalid-backup.json", {"app": "not-plaisio", "stores": {"notes": []}}
    )
    page.locator("[data-offline-snapshot-file]").set_input_files(invalid_path)
    expect(page.locator("[data-backup-status]")).to_contain_text("Backup rejected")
    expect(page.locator("#backup-restore-dialog")).not_to_have_attribute("open", "")
    assert _note_ids(page) == before_invalid
    malformed_path = _write_snapshot_file(tmp_path, "malformed.json", "{not json")
    page.locator("[data-offline-snapshot-file]").set_input_files(malformed_path)
    expect(page.locator("[data-backup-status]")).to_contain_text("not valid JSON")
    expect(page.locator("#backup-restore-dialog")).not_to_have_attribute("open", "")
    assert _note_ids(page) == before_invalid

    # Merge restore adds missing backup records and keeps newer local records.
    page.locator("[data-offline-snapshot-file]").set_input_files(backup_path)
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open === true"
    )
    restore_dialog = page.locator("#backup-restore-dialog")
    expect(restore_dialog.locator("[data-backup-restore-summary]")).to_contain_text(
        "valid PLAISIO backup"
    )
    expect(restore_dialog.locator("[data-backup-restore-contents]")).to_contain_text(
        "Notes: 3"
    )
    expect(restore_dialog.locator('input[name="backup-restore-mode"][value="merge"]')).to_be_checked()
    confirm = restore_dialog.locator("[data-backup-restore-confirm]")
    expect(confirm).to_have_text("Merge backup")
    restore_dialog.locator('input[name="backup-restore-mode"][value="replace"]').check()
    expect(confirm).to_have_text("Replace this device's data")
    restore_dialog.locator('input[name="backup-restore-mode"][value="merge"]').check()
    expect(confirm).to_have_text("Merge backup")
    confirm.click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    expect(page.locator("[data-backup-status]")).to_contain_text("using Merge")
    assert _note_ids(page) == sorted(
        [
            "demo-note-hear",
            "demo-note-standalone",
            "demo-note-word",
            "local-after-backup",
        ]
    )

    # Replace restore deletes local-only records and restores exactly the backup.
    page.locator("[data-offline-snapshot-file]").set_input_files(backup_path)
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open === true"
    )
    restore_dialog.locator('input[name="backup-restore-mode"][value="replace"]').check()
    restore_dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    expect(page.locator("[data-backup-status]")).to_contain_text("using Replace")
    assert _note_ids(page) == ["demo-note-hear", "demo-note-standalone", "demo-note-word"]
    assert page.evaluate(
        "async () => (await window.BHFOfflineDB.list('highlights')).length === 1 && "
        "(await window.BHFOfflineDB.list('savedStudies')).length === 1"
    )

    # Older schema version 1 backups remain compatible and merge through the same dialog.
    legacy_payload = {
        "app": payload["app"],
        "schema_version": 1,
        "stores": {"notes": []},
    }
    legacy_payload["stores"]["notes"] = [
        {
            "id": "legacy-note",
            "book": None,
            "chapter": None,
            "start_verse": None,
            "end_verse": None,
            "selected_text": "",
            "body": "Legacy backup note",
            "created_at": "2026-01-01T00:00:00.000Z",
            "updated_at": "2026-01-01T00:00:00.000Z",
            "canonical_object_ids": [],
        }
    ]
    legacy_path = _write_snapshot_file(tmp_path, "legacy-backup.json", legacy_payload)
    page.locator("[data-offline-snapshot-file]").set_input_files(legacy_path)
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open === true"
    )
    expect(restore_dialog.locator("[data-backup-restore-summary]")).to_contain_text(
        "older schema version 1, compatible"
    )
    restore_dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    assert "legacy-note" in _note_ids(page)
    assert len(_note_ids(page)) == 4

    # Last backup metadata remains available after reload.
    page.reload(wait_until="load")
    page.wait_for_selector('html[data-reader-ready="true"]', state="attached")
    _open_settings(page)
    expect(page.locator("[data-last-backup-status]")).not_to_contain_text(
        "No backup created yet"
    )
    _close_settings(page)


def test_explore_accessible_labels_research_library_and_word_study_smoke(
    page, explorer_app_base_url
):
    set_viewport(page, 1440, 1100, False)
    open_home(page, explorer_app_base_url)
    select_passage(page, "John", 1)
    page.locator('[data-testid="app-dock-explore"]').click()
    page.wait_for_function(
        "() => window.BHFStudyCompanion?.getState?.().mode === 'explore'"
    )
    wait_for_panel_animations_idle(page)

    primary = page.locator('[data-testid="companion-narrative-explorer"]')
    expect(primary).to_be_visible()
    expect(primary).to_have_attribute(
        "aria-label", "Open Narrative Explorer for the selected passage"
    )
    assert primary.get_attribute("data-companion-resource-label") == "Narrative Explorer"
    subjects = page.evaluate(
        """() => Array.from(document.querySelectorAll(
          "[data-companion-recommended] [data-companion-resource]"
        )).filter((el) => {
          const rect = el.getBoundingClientRect();
          return rect.width > 0 && rect.height > 0;
        }).map((el) => ({
          label: (el.querySelector("strong")?.textContent || el.textContent || "").trim(),
          destination: [
            el.dataset.companionResource || "",
            el.dataset.companionResourceMode || "",
            el.dataset.companionResearchSubject || "",
            el.dataset.companionResearchState || "",
          ].join("|"),
        }))"""
    )
    assert len(subjects) == 7
    assert len({item["label"] for item in subjects}) == 7
    assert len({item["destination"] for item in subjects}) == 7

    research_button = (
        page.locator("[data-companion-explore-catalogue] button")
        .filter(has_text="Research Library")
        .first
    )
    expect(research_button).to_be_visible()
    research_button.click()
    library = page.locator("[data-companion-resource-host] .unified-research-library")
    expect(library).to_be_visible(timeout=DEFAULT_RESEARCH_TIMEOUT_MS)
    expect(library.locator('.unified-research-filters select[name="source"]')).to_be_visible(
        timeout=DEFAULT_RESEARCH_TIMEOUT_MS
    )
    expect(page.locator("[data-companion-reference]")).to_contain_text("Research Library")
    expect(page.locator("[data-companion-reference]")).not_to_contain_text("Study Resource")

    # Word Study and interlinear lexicon remain available after the UI refinements.
    page.locator('[data-testid="app-dock-bible"]').click()
    page.wait_for_function("() => document.body.dataset.appSection === 'bible'")
    select_passage(page, "John", 1)
    page.locator(
        '#chapter-reader .reader-pane.is-active [data-verse="1"] .verse-text'
    ).click()
    page.wait_for_function(
        "() => window.BHFStudySelection?.getState?.().startVerse === 1"
    )
    page.locator('[data-passage-action="word_study"]').click()
    panel = page.locator("#lexicon-panel")
    expect(panel.locator("[data-lexicon-study-output]")).to_be_visible(timeout=30000)
    expect(panel.locator("[data-interlinear-word-study]")).to_be_visible(timeout=30000)
    expect(
        panel.locator("[data-interlinear-host] [data-interlinear-verse]").first
    ).to_be_visible(timeout=30000)
