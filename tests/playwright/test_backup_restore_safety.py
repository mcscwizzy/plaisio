from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.playwright.support import open_home, select_passage


playwright_sync = pytest.importorskip(
    "playwright.sync_api",
    reason="Playwright Chromium tests require the optional playwright dependency.",
)
expect = playwright_sync.expect

pytestmark = [pytest.mark.playwright]


def _open_app(page, base_url: str) -> None:
    open_home(page, base_url)
    page.wait_for_function(
        "() => Boolean(window.BHFBackup && window.BHFOfflineDB && window.BHFStudyPanels)"
    )
    select_passage(page, "Genesis", 1)


def _seed(page, stores: dict[str, list[dict]]) -> None:
    page.evaluate(
        """async (stores) => {
          const db = await window.BHFOfflineDB.openDatabase();
          await new Promise((resolve, reject) => {
            const names = Object.keys(stores);
            const tx = db.transaction(names, "readwrite");
            for (const name of names) {
              const store = tx.objectStore(name);
              for (const record of stores[name]) store.put(record);
            }
            tx.oncomplete = () => resolve();
            tx.onerror = () => reject(tx.error);
            tx.onabort = () => reject(tx.error || new Error("seed aborted"));
          });
        }""",
        stores,
    )


def _db_records(page, store_name: str) -> list[dict]:
    return page.evaluate(
        "async (name) => window.BHFOfflineDB.list(name)",
        store_name,
    )


def _note_record(note_id: str, body: str, updated_at: str = "2026-12-31T10:00:00.000Z") -> dict:
    return {
        "id": note_id,
        "book": "Genesis",
        "chapter": 1,
        "start_verse": 1,
        "end_verse": 1,
        "selected_text": "",
        "body": body,
        "created_at": updated_at,
        "updated_at": updated_at,
        "canonical_object_ids": [],
        "tags": [],
        "links": [],
        "source": "local",
    }


def _highlight_record(highlight_id: str, text: str) -> dict:
    return {
        "id": highlight_id,
        "book": "Genesis",
        "chapter": 1,
        "start_verse": 1,
        "end_verse": 1,
        "selected_text": text,
        "created_at": "2026-12-31T10:00:00.000Z",
        "updated_at": "2026-12-31T10:00:00.000Z",
    }


def _saved_record(saved_id: str, title: str) -> dict:
    return {
        "id": saved_id,
        "title": title,
        "book": "Genesis",
        "chapter": 1,
        "start_verse": 1,
        "end_verse": 1,
        "selected_text": "In the beginning",
        "study_type": "word_study",
        "created_at": "2026-12-31T10:00:00.000Z",
        "updated_at": "2026-12-31T10:00:00.000Z",
    }


def _map_record(map_id: str, title: str) -> dict:
    return {
        "id": map_id,
        "title": title,
        "selected_text": "Plain of Shinar",
        "places": [],
        "created_at": "2026-12-31T10:00:00.000Z",
        "updated_at": "2026-12-31T10:00:00.000Z",
    }


def _snapshot(notes: list[dict] | None = None) -> dict:
    return {
        "app": "bhf-bible-reader",
        "schema_version": 2,
        "db_name": "bhf-offline",
        "db_version": 10,
        "exported_at": "2026-12-31T10:00:00.000Z",
        "stores": {
            "notes": notes if notes is not None else [],
            "highlights": [],
            "savedStudies": [],
            "mapStudies": [],
            "mutationQueue": [],
            "tombstones": [],
        },
    }


def _write_backup(tmp_path: Path, name: str, payload: dict) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _open_backup_dialog(page, path: Path) -> None:
    page.locator("[data-offline-snapshot-file]").set_input_files(str(path))
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open === true"
    )


def test_invalid_snapshots_are_rejected_before_writes(page, explorer_app_base_url, tmp_path):
    _open_app(page, explorer_app_base_url)
    local_note = _note_record("local-keep", "Local note must remain")
    _seed(page, {"notes": [local_note]})

    invalid_cases = [
        ("empty-stores.json", _snapshot() | {"stores": {}}, "no personal study stores"),
        (
            "incomplete-schema2.json",
            {k: (dict(v) if isinstance(v, dict) else v) for k, v in _snapshot().items()}
            | {"stores": {"notes": [_note_record("n1", "Missing stores")]}},
            "incomplete: missing",
        ),
        (
            "invalid-id.json",
            _snapshot([{"id": "   ", "body": "Bad id"}]),
            "invalid record ID",
        ),
        (
            "duplicate-id.json",
            _snapshot([_note_record("dupe", "First"), _note_record("dupe", "Second")]),
            'duplicate record ID "dupe"',
        ),
    ]
    for filename, payload, expected_error in invalid_cases:
        path = _write_backup(tmp_path, filename, payload)
        page.locator("[data-offline-snapshot-file]").set_input_files(str(path))
        status = page.locator("[data-backup-status]")
        expect(status).to_contain_text(expected_error, timeout=5000)
        assert page.evaluate("() => document.querySelector('#backup-restore-dialog')?.open === true") is False
        assert sorted(record["id"] for record in _db_records(page, "notes")) == ["local-keep"]

    # Direct database restore entry points reject malformed input before opening a transaction.
    for mode in ("merge", "replace"):
        error = page.evaluate(
            """async (mode) => {
              const snapshot = {
                app: "bhf-bible-reader",
                schema_version: 2,
                stores: {notes: [{id: "dup", body: "one"}, {id: "dup", body: "two"}]},
              };
              try {
                await window.BHFOfflineDB[mode === "replace" ? "replaceSnapshot" : "mergeSnapshot"](snapshot);
                return "";
              } catch (failure) {
                return failure.message || String(failure);
              }
            }""",
            mode,
        )
        assert "duplicate record ID" in error
        assert "No records were changed" in error
        assert sorted(record["id"] for record in _db_records(page, "notes")) == ["local-keep"]


def test_legacy_missing_stores_and_offline_pack_state_are_preserved(
    page, explorer_app_base_url, tmp_path
):
    _open_app(page, explorer_app_base_url)
    device_metadata = [
        {
            "id": "pack:study",
            "payload": {"pack_id": "study", "response_count": 4, "installed": True},
            "cachedAt": "2026-12-30T12:00:00.000Z",
        },
        {
            "id": "pack:maps",
            "payload": {"pack_id": "maps", "response_count": 2, "cache_version": "keep"},
            "cachedAt": "2026-12-30T12:00:00.000Z",
        },
        {
            "id": "pack:sources",
            "payload": {"pack_id": "sources", "response_count": 1},
            "cachedAt": "2026-12-30T12:00:00.000Z",
        },
        {
            "id": "pack:podcast_public",
            "payload": {"pack_id": "podcast_public", "response_count": 3},
            "cachedAt": "2026-12-30T12:00:00.000Z",
        },
        {
            "id": "pack:lexicon",
            "payload": {"pack_id": "lexicon", "entry_count": 9},
            "cachedAt": "2026-12-30T12:00:00.000Z",
        },
    ]
    _seed(
        page,
        {
            "notes": [_note_record("local-note", "Local note")],
            "highlights": [_highlight_record("local-highlight", "Local highlight")],
            "savedStudies": [_saved_record("local-saved", "Local saved study")],
            "mapStudies": [_map_record("local-map", "Local map study")],
            "metadata": device_metadata,
            "translations": [{"id": "web", "translation": "World English Bible"}],
            "lexiconPack": [{"id": "pack", "entries": [{"term": "logos"}]}],
        },
    )

    # Exported backups contain portable personal data only and no pack metadata.
    exported = page.evaluate("async () => window.BHFOfflineDB.exportSnapshot()")
    exported_stores = exported["stores"]
    assert set(exported_stores) == {
        "notes",
        "highlights",
        "savedStudies",
        "mapStudies",
        "mutationQueue",
        "tombstones",
    }
    assert "metadata" not in exported_stores
    assert "translations" not in exported_stores
    assert "lexiconPack" not in exported_stores

    # A schema-1 backup with notes only omits highlights, saved studies, and map studies.
    # Replace must not treat those absent stores as permission to delete local data.
    legacy = _snapshot([_note_record("backup-legacy-note", "Legacy replaced note")])
    legacy["schema_version"] = 1
    legacy["stores"] = {
        "notes": legacy["stores"]["notes"],
        "metadata": [
            {
                "id": "pack:study",
                "payload": {"pack_id": "study", "installed": False, "response_count": 0},
                "cachedAt": "2000-01-01T00:00:00.000Z",
            },
            {"id": "pack:research", "payload": {"installed": True}},
        ],
    }
    legacy_path = _write_backup(tmp_path, "legacy-notes-only.json", legacy)
    _open_backup_dialog(page, legacy_path)
    expect(page.locator("[data-backup-restore-summary]")).to_contain_text("schema version 1")
    dialog = page.locator("#backup-restore-dialog")
    dialog.locator('input[name="backup-restore-mode"][value="replace"]').check()
    dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )

    assert sorted(record["id"] for record in _db_records(page, "notes")) == ["backup-legacy-note"]
    assert sorted(record["id"] for record in _db_records(page, "highlights")) == ["local-highlight"]
    assert sorted(record["id"] for record in _db_records(page, "savedStudies")) == ["local-saved"]
    assert sorted(record["id"] for record in _db_records(page, "mapStudies")) == ["local-map"]
    metadata_by_id = {entry["id"]: entry for entry in _db_records(page, "metadata")}
    for expected in device_metadata:
        assert metadata_by_id[expected["id"]] == expected
    assert "pack:research" not in metadata_by_id
    translations_by_id = {entry["id"]: entry for entry in _db_records(page, "translations")}
    assert translations_by_id["web"] == {"id": "web", "translation": "World English Bible"}
    assert _db_records(page, "lexiconPack") == [{"id": "pack", "entries": [{"term": "logos"}]}]


def test_failure_midway_rolls_back_merge_and_replace(page, explorer_app_base_url, tmp_path):
    _open_app(page, explorer_app_base_url)
    _seed(
        page,
        {
            "notes": [_note_record("local-note", "Local note")],
            "highlights": [_highlight_record("local-highlight", "Local highlight")],
            "savedStudies": [_saved_record("local-saved", "Local saved study")],
            "mapStudies": [_map_record("local-map", "Local map study")],
        },
    )
    backup = _snapshot(
        [
            _note_record("backup-first", "First backup note", "2026-12-31T11:00:00.000Z"),
            _note_record("backup-trigger", "Trigger failing note", "2026-12-31T11:00:00.000Z"),
        ]
    )
    backup["stores"]["highlights"] = [_highlight_record("backup-highlight", "Backup highlight")]
    backup_path = _write_backup(tmp_path, "mid-failure.json", backup)

    page.evaluate(
        """() => {
          window.__originalIdbPut = IDBObjectStore.prototype.put;
          IDBObjectStore.prototype.put = function(value, key) {
            if (value && value.id === "backup-trigger") {
              throw new DOMException("Simulated write failure", "QuotaExceededError");
            }
            return window.__originalIdbPut.call(this, value, key);
          };
        }"""
    )

    dialog = page.locator("#backup-restore-dialog")
    # Merge failure: backup-first was already written before the trigger throws.
    _open_backup_dialog(page, backup_path)
    dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.dataset.restoreState === 'error'"
    )
    error_text = dialog.locator("[data-backup-restore-error]").inner_text()
    assert "rolled back" in error_text
    assert "No records were changed" in error_text
    assert "Simulated write failure" in error_text
    assert page.evaluate("() => document.querySelector('#backup-restore-dialog').open") is True
    assert sorted(record["id"] for record in _db_records(page, "notes")) == ["local-note"]
    assert sorted(record["id"] for record in _db_records(page, "highlights")) == ["local-highlight"]
    expect(dialog.locator("[data-backup-restore-confirm]")).to_be_enabled()
    expect(dialog.locator("[data-backup-restore-confirm]")).to_have_text("Merge backup")
    expect(page.locator("[data-backup-status]")).to_contain_text("rolled back")

    # Retry merge after the failure without closing the dialog.
    page.evaluate("() => { IDBObjectStore.prototype.put = window.__originalIdbPut; }")
    dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    assert sorted(record["id"] for record in _db_records(page, "notes")) == [
        "backup-first",
        "backup-trigger",
        "local-note",
    ]
    assert sorted(record["id"] for record in _db_records(page, "highlights")) == [
        "backup-highlight",
        "local-highlight",
    ]

    # Replace failure: the clear and earlier puts must roll back together.
    page.evaluate(
        """() => {
          window.__originalIdbPut = IDBObjectStore.prototype.put;
          IDBObjectStore.prototype.put = function(value, key) {
            if (value && value.id === "backup-trigger") {
              throw new DOMException("Simulated replace failure", "QuotaExceededError");
            }
            return window.__originalIdbPut.call(this, value, key);
          };
        }"""
    )
    _open_backup_dialog(page, backup_path)
    dialog.locator('input[name="backup-restore-mode"][value="replace"]').check()
    dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.dataset.restoreState === 'error'"
    )
    replace_error = dialog.locator("[data-backup-restore-error]").inner_text()
    assert "rolled back" in replace_error
    assert "No records were changed" in replace_error
    assert "Simulated replace failure" in replace_error
    assert page.evaluate("() => document.querySelector('#backup-restore-dialog').open") is True
    assert sorted(record["id"] for record in _db_records(page, "notes")) == [
        "backup-first",
        "backup-trigger",
        "local-note",
    ]
    expect(dialog.locator("[data-backup-restore-confirm]")).to_have_text(
        "Replace this device's data"
    )

    # Retry replace: now commits the replacement and removes local-only records.
    page.evaluate("() => { IDBObjectStore.prototype.put = window.__originalIdbPut; }")
    dialog.locator("[data-backup-restore-confirm]").click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    assert sorted(record["id"] for record in _db_records(page, "notes")) == [
        "backup-first",
        "backup-trigger",
    ]
    assert sorted(record["id"] for record in _db_records(page, "highlights")) == ["backup-highlight"]


def test_restore_dialog_blocks_interruption_and_duplicate_submission(
    page, explorer_app_base_url, tmp_path
):
    _open_app(page, explorer_app_base_url)
    _seed(page, {"notes": [_note_record("local-note", "Local note")]})
    backup_path = _write_backup(
        tmp_path,
        "delayed.json",
        _snapshot([_note_record("delayed-note", "Restored after delay")]),
    )
    second_path = _write_backup(
        tmp_path,
        "second.json",
        _snapshot([_note_record("second-note", "Second backup")]),
    )
    page.evaluate(
        """() => {
          window.__restoreCalls = 0;
          const original = window.BHFOfflineDB.mergeSnapshot;
          window.BHFOfflineDB.mergeSnapshot = async (...args) => {
            window.__restoreCalls += 1;
            await new Promise((resolve) => setTimeout(resolve, 500));
            return original(...args);
          };
        }"""
    )
    _open_backup_dialog(page, backup_path)
    dialog = page.locator("#backup-restore-dialog")
    confirm = dialog.locator("[data-backup-restore-confirm]")
    cancel = dialog.locator("[data-backup-restore-cancel]")
    close = dialog.locator("[data-backup-restore-close]")
    replace_radio = dialog.locator('input[name="backup-restore-mode"][value="replace"]')

    confirm.click()
    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.dataset.restoreState === 'restoring'"
    )
    expect(dialog.locator(".backup-restore-panel")).to_have_attribute("aria-busy", "true")
    expect(confirm).to_be_disabled()
    expect(cancel).to_be_disabled()
    expect(close).to_be_disabled()
    expect(replace_radio).to_be_disabled()

    # Escape (cancel), backdrop click, close helper, duplicate form submission, and
    # a second file selection must not interrupt or start a second restore.
    blocked = page.evaluate(
        """() => {
          const dialog = document.querySelector("#backup-restore-dialog");
          const cancelEvent = new Event("cancel", {cancelable: true});
          dialog.dispatchEvent(cancelEvent);
          dialog.click();
          const helperClosed = window.BHFBackup.closeRestoreDialog();
          const form = dialog.querySelector("form");
          form.dispatchEvent(new Event("submit", {bubbles: true, cancelable: true}));
          document.querySelector("[data-backup-restore-confirm]")
            .dispatchEvent(new MouseEvent("click", {bubbles: true, cancelable: true}));
          return {
            cancelPrevented: cancelEvent.defaultPrevented,
            helperClosed,
            stillOpen: dialog.open,
          };
        }"""
    )
    assert blocked == {"cancelPrevented": True, "helperClosed": False, "stillOpen": True}
    page.locator("[data-offline-snapshot-file]").set_input_files(str(second_path))
    page.wait_for_timeout(100)
    assert page.evaluate("() => window.__restoreCalls") == 1
    assert page.evaluate("() => document.querySelector('#backup-restore-dialog').open") is True

    page.wait_for_function(
        "() => document.querySelector('#backup-restore-dialog')?.open !== true"
    )
    assert page.evaluate("() => window.__restoreCalls") == 1
    assert page.evaluate("() => document.querySelector('#backup-restore-dialog').dataset.restoreState") == "complete"
    expect(page.locator("[data-backup-status]")).to_contain_text("using Merge")
    assert sorted(record["id"] for record in _db_records(page, "notes")) == [
        "delayed-note",
        "local-note",
    ]
    expect(confirm).to_be_enabled()
    expect(cancel).to_be_enabled()
    expect(close).to_be_enabled()
    expect(replace_radio).to_be_enabled()


def test_backup_restores_onto_another_device_and_refreshes_study_views(
    page, explorer_app_base_url, tmp_path
):
    _open_app(page, explorer_app_base_url)
    source_note = _note_record("device-one-note", "Restored on device two")
    source_highlight = _highlight_record("device-one-highlight", "Restored highlight text")
    source_saved = _saved_record("device-one-saved", "Restored saved study")
    source_map = _map_record("device-one-map", "Restored map study")
    _seed(
        page,
        {
            "notes": [source_note],
            "highlights": [source_highlight],
            "savedStudies": [source_saved],
            "mapStudies": [source_map],
        },
    )
    exported = page.evaluate("async () => window.BHFOfflineDB.exportSnapshot()")
    backup_path = _write_backup(tmp_path, "device-one-backup.json", exported)

    browser = page.context.browser
    assert browser is not None
    second_context = browser.new_context(viewport={"width": 1440, "height": 1000})
    second_page = second_context.new_page()
    second_page.set_default_timeout(30000)
    try:
        _open_app(second_page, explorer_app_base_url)
        second_page.evaluate("() => { window.__deviceMarker = 'still-same-page'; }")
        assert _db_records(second_page, "notes") == []
        _open_backup_dialog(second_page, backup_path)
        dialog = second_page.locator("#backup-restore-dialog")
        dialog.locator("[data-backup-restore-confirm]").click()
        second_page.wait_for_function(
            "() => document.querySelector('#backup-restore-dialog')?.open !== true"
        )
        expect(second_page.locator("[data-backup-status]")).to_contain_text("using Merge")

        assert second_page.evaluate("() => window.__deviceMarker") == "still-same-page"
        assert sorted(record["id"] for record in _db_records(second_page, "notes")) == ["device-one-note"]
        assert sorted(record["id"] for record in _db_records(second_page, "highlights")) == [
            "device-one-highlight"
        ]
        assert sorted(record["id"] for record in _db_records(second_page, "savedStudies")) == [
            "device-one-saved"
        ]
        assert sorted(record["id"] for record in _db_records(second_page, "mapStudies")) == [
            "device-one-map"
        ]

        # All affected personal study views refresh without a page reload.
        expect(
            second_page.locator('#notes-list .note-card[data-note-id="device-one-note"]')
        ).to_contain_text("Restored on device two")
        expect(second_page.locator("#highlights-list")).to_contain_text(
            "Restored highlight text"
        )
        expect(second_page.locator("#saved-studies-list")).to_contain_text(
            "Restored saved study"
        )
    finally:
        second_context.close()
