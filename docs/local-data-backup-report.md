# Local-First Data & Backup Implementation Report

## Scope and isolation

This change replaces PLAISIO's provider-specific Cloud Sync (OneDrive and
CloudKit) with a local-first, provider-agnostic Data & Backup system.

- Worktree: `.worktrees/plaisio-data-backup`
- Branch: `feature/local-data-backup`
- Base: `origin/preview` at `ed1fdfce`
- Changes are committed on `feature/local-data-backup` and pushed for draft
  pull request review against `preview`. Nothing was merged or deployed.
- The original working directory was not modified. The implementation is
  independent of the Research Console retirement workstream.

## Target architecture

Personal study data remains browser-local in existing IndexedDB and
localStorage stores. Local saves happen immediately and never depend on backup
availability.

A separate Backup Manager (`bhf_web/static/data-backup.js`) owns backup
serialization, scheduling, destination handling, write verification, history,
status, and restore. It uses runtime API capability detection:

- Persistent user-selected directory access when the browser exposes it
  (`showDirectoryPicker`, permission querying, and directory handles).
- Manual encrypted portable download/import when persistent directory access is
  absent. Manual exports use the same encrypted `plaisio-backup` envelope and
  ask for the backup passphrase, so Safari and iOS can create encrypted backup
  files. A readable JSON download remains available only as a separate,
  explicitly selected option with a privacy notice.
- The settings UI reports the actual capability instead of claiming automatic
  external backups are active.
- Browser-origin storage is never presented as an independent external backup.

The operating system and the user's chosen storage provider handle cloud sync
for a selected folder. PLAISIO does not authenticate with or integrate
directly against iCloud Drive, OneDrive, Google Drive, Dropbox, or similar
providers.

## Implementation summary

### Reused components

- Existing IndexedDB personal data stores and `offlineDb.exportSnapshot()` /
  restore validation logic.
- Existing schema versioning and record validation.
- Existing encryption primitives and passphrase UI in the rewritten shared
  `bhf_web/static/study-vault.js` (`BHFStudyVault`). Provider code was removed,
  while legacy `.bhfvault` encrypt/decrypt and readable sharing remain.
- Existing backup/restore summary dialog wiring in
  `bhf_web/static/backup-restore.js`.
- Existing PWA export/import entry points, delegated to the Backup Manager when
  available with legacy fallback.

### Personal data inventory

Included in backups:

- Notes, including HEAR journal notes (`notes`).
- Highlights (`highlights`).
- Saved passages and saved studies (`savedStudies`).
- Personal map studies (`mapStudies`).
- Queued portable offline mutation metadata (`mutationQueue`).
- Deletion markers / tombstones (`tombstones`).
- Preferences (`bhf-theme`, reader appearance, translation choice, reader
  mode, reader tabs, speech settings, and Study Companion display settings).
- Reading progress and navigation state (`bhf-reader-location`,
  `bhf-recent-passages`, `bhf-app-section`, `bhf-mobile-section`).

Intentionally excluded and documented in `docs/study-vault-sync.md`:

- Authentication tokens, OAuth/provider credentials, and API keys.
- Browser-specific filesystem handles (`data-backup-directory`).
- Device-local backup state and recovery snapshots.
- Downloaded Bible translations and imported translation files.
- Public research artifacts, study packs, lexicon packs, chapter/search/API
  caches, and other rebuildable caching data.
- Private podcast ingestion data under `.bhf-data`.
- A dedicated personal research trail store: the current application has no
  local personal research trail store; research trails are public read-only
  content. Saved studies/notes that reference research are backed up through
  their normal stores.
- A dedicated bookmark store: saved passages and saved studies implement the
  current saving behavior and are backed up.

### Backup format and integrity

New backups use the versioned `plaisio-backup` envelope
(`backup_format_version: 1`, `schema_version: 3`) with:

- Creation timestamp, app identifier, device identifier, and unique backup ID.
- Portable personal data stores, preferences, and reading progress.
- SHA-256 integrity digest checked before restore processing.
- Encrypted folder backups using PBKDF2-SHA256 (310,000 iterations) and
  AES-GCM. Backup files carry the KDF salt and IV, so another device can
  restore with only the passphrase. No inaccessible device-specific secret is
  required.
- For automatic device backups, a non-extractable derived CryptoKey can be
  cached in IndexedDB to avoid repeated passphrase prompts. The backup file
  itself does not depend on that device cache for cross-device recovery.
- Device-isolated, timestamped, unique filenames (`.bhfbackup`) and a bounded
  rolling history of five files per device. Pruning only removes that device's
  own older files.
- Temporary-file writes, read-back verification, and safe replacement where
  supported. Status is updated only after verification succeeds.

Legacy schema version 1/2 plain JSON backups and legacy encrypted `.bhfvault`
files remain restorable. New snapshots upgrade schema 3 in
`BHFDataBackup.buildSnapshot`; existing schema validation supports 1, 2, and 3.

### Automatic backup behavior

- `offline/db.js` dispatches `bhf:personal-data-changed` on portable store
  `put`/`remove`.
- LocalStorage preference/reading-progress keys are tracked through a safe
  wrapper and cross-tab `storage` events.
- Changes are consolidated with a debounce (2.5 s default).
- Backups are also triggered when the app opens with pending changes, when
  folder access becomes available again (focus, visibility, online), and on
  **Back Up Now**.
- Pending state persists across application restarts in localStorage and
  IndexedDB.
- Failed backups retry safely with bounded backoff for transient errors;
  permission, missing destination, and passphrase problems stop and expose a
  reconnect/config workflow.
- A write-in-progress guard prevents concurrent writes. Backup generation does
  not block local saves. Page-unload/background execution is not required.

## Review findings and fixes

The acceptance review found one requirement gap and corrected it:

- **Manual exports on Safari and iOS were always unencrypted JSON.** The manual
  fallback path in `bhf_web/static/data-backup.js` wrote a plain snapshot when
  no folder handle was available, so restricted browsers could not encrypt a
  manual backup. Manual export now defaults to an encrypted, passphrase-based
  `plaisio-backup` file that carries its KDF salt and IV for cross-device
  recovery. Cancelling the passphrase prompt writes no file. A new explicit
  **Export readable JSON backup** control under **Readable JSON backup (not
  encrypted)** writes the plain file and shows a privacy notice. The settings
  copy, status messages, and `docs/study-vault-sync.md` / `docs/web-pwa.md`
  were updated to match.
- **UI save-versus-backup distinction.** The last-backup line now says whether
  the file was saved to a folder, downloaded as an encrypted file, or
  downloaded as a readable JSON file. Export status messages distinguish a
  folder backup, an encrypted download, and a readable download.

The other review areas were checked against the implementation and tests and
had no verified defect in this review:

- Cross-device encrypted restore uses only the passphrase; the KDF salt,
  iterations, and IV are in the backup file.
- Legacy plain schema 1/2 backups and `.bhfvault` files still parse and restore.
- Portable stores, preferences, and reading progress are included in snapshots
  and restored through validation.
- Existing IndexedDB and localStorage records are not migrated or deleted on
  upgrade; only obsolete cloud-sync token records are removed.
- Pending state, debounce, single-write guard, retry backoff, permission
  revocation, reconnect, and interrupted-write cleanup are covered in the
  frontend tests.
- Device-scoped filenames and pruning keep multiple devices from overwriting or
  deleting another device's files. Pruning matches only this device's own
  `plaisio-backup-<device>-*` files.
- Onboarding is optional, dismissible, marks completion in localStorage, and is
  skipped for detected existing users and test-mode sessions.
- Retired OneDrive/CloudKit code, CSP origins, runtime variables, and compose
  entries have no remaining runtime references.
- Restore validation rejects malformed, corrupted, tampered, incomplete,
  wrong-passphrase, duplicate-ID, invalid-ID, unsupported-schema, and
  prototype-pollution-shaped backups before any write. Oversized preference
  values are rejected; no separate whole-file size cap is enforced and file
  parsing remains in browser memory.

### Settings UI

The previous Backup & Restore section was replaced with **Data & Backup** in
`bhf_web/templates/index.html`, including:

- Local storage status.
- Backup destination.
- Automatic backup availability and status.
- Last successful backup.
- Pending or failed backup status.
- Backup encryption status.
- Backup counts (notes, highlights, saved passages, HEAR journals, map
  studies).
- **Back Up Now**, **Change Backup Location**, **Reconnect backup folder**,
  **Restore from Backup**.
- Explanations for restricted environments and an optional encrypted vault
  file section.
- Optional first-run personal data protection dialog with the three requested
  choices and exact guidance text:
  "Your personal study data belongs to you. Choose where PLAISIO stores your
  backups. We recommend using a folder in iCloud Drive, OneDrive, or another
  cloud-backed directory to keep your backups accessible across your devices."

First-run setup is not mandatory. Existing users with personal data,
preferences, backup markers, or an existing onboarding marker are detected and
marked as existing users without showing forced onboarding. When localStorage
is unavailable, automatic onboarding is skipped. Test-mode sessions also skip
automatic onboarding.

### Restore safeguards

`bhf_web/static/data-backup.js` and `bhf_web/static/backup-restore.js` enforce:

- JSON/file format validation before writes.
- Integrity verification for new format backups.
- Safe decryption with passphrase or legacy `.bhfvault` handling.
- Schema compatibility and record validation, including invalid/preferences
  entries and prototype-pollution-shaped keys.
- Content summary and clear merge/replace explanation.
- Recovery snapshot of current data (`vaultSettings` ID
  `data-backup-recovery-snapshot`) before applying.
- Explicit confirmation before merging or replacing.
- Rejection of corrupted, incomplete, unsupported, duplicate-ID, invalid-ID,
  wrong-passphrase, or malicious backups before any data write.
- Transactional store application through existing offline DB restore logic.

## Removed Cloud Sync components

- Removed OneDrive OAuth/PKCE flow, Microsoft Graph upload/download calls,
  CloudKit loader/database code, provider connection/sync UI, and provider
  credential handling from `bhf_web/static/study-vault.js`.
- Removed runtime provider configuration (`studyVault` block including
  `BHF_ONEDRIVE_*` and `BHF_CLOUDKIT_*` variables) from `bhf_web/runtime.py`
  and provider environment entries from `docker-compose.yml`.
- Removed OneDrive/Graph and CloudKit origins and the CloudKit script allowance
  from CSP/connect-src/frame-src in `bhf_web/security.py`.
- Replaced old Cloud Sync UI controls and documentation copy.
- Removed obsolete local provider token records (`study-vault-settings`,
  `study-vault-device-key`) during Data & Backup initialization; no
  user-owned cloud files were deleted and no user access was revoked.
- Updated service worker cache version to `v92` and precached
  `data-backup.js?v=20270101data1`.

## Migration and rollback

- Existing personal study records stay in their existing local stores. No
  store key migration or destructive change is performed.
- Existing legacy backups remain importable: plain schema 1/2 JSON through
  **Restore from Backup**, and `.bhfvault` files through the encrypted vault
  restore control.
- To migrate an old cloud-stored encrypted vault, the user downloads the
  `.bhfvault` file from the provider's normal file interface and restores it
  locally with the old passphrase. PLAISIO does not access or delete provider
  files.
- Rollback to a previous PLAISIO version restores the old Cloud Sync UI, and
  provider access would need to be reauthorized. Personal study data remains in
  the same IndexedDB/localStorage stores.
- Removed `BHF_ONEDRIVE_*` and `BHF_CLOUDKIT_*` environment variables are
  documented as retired in `docs/study-vault-sync.md`; they are no longer read
  by the application.

## Browser limitations

- Persistent folder backups and automatic external backup scheduling require a
  browser with user-selected directory handle APIs. Safari, iOS PWAs, and other
  restricted environments keep automatic local saves and offer manual
  download/import through the operating system's Files interface.
- Directory handles are browser-specific and can be revoked by the browser or
  user; PLAISIO detects permission loss and missing folders and offers
  reconnect. Handles are excluded from portable backups.
- Restoring on a new device requires the backup passphrase for encrypted
  backups. A forgotten passphrase cannot be recovered.
- No background execution or page-unload backup writes are assumed.
- Multiple devices writing to one folder do not merge data; each device writes
  its own versioned files to prevent silent overwrite.

## Verification results

Run in `.worktrees/plaisio-data-backup`:

- `node --test tests/frontend/*.test.js`: **422 passed, 0 failed**, including
  13 new tests in `tests/frontend/data-backup.test.js` covering serialization,
  schema migrations, cross-device passphrase recovery, restore validation,
  encrypted versioned writes/verification/pruning/device isolation,
  debouncing/restart/concurrency, permission changes/reconnect, interrupted
  writes, manual fallback, capability detection, restore safeguards, and
  optional onboarding/existing-user detection.
- `node --check` on `data-backup.js`, `study-vault.js`, `backup-restore.js`,
  `pwa.js`, `offline/db.js`: passed.
- `python3 -m py_compile tests/playwright/test_ui_refinement.py`: passed.
- Python pytest suites were verified in the final acceptance run; see the
  section below.
- `git diff --check`: clean.
- Main working tree untouched.

## Final acceptance verification (2027-01-02)

Environment used inside `.worktrees/plaisio-data-backup`:

- Repository Python environment `.venv` (Python 3.13.15, pytest 9.2.0,
  Playwright 1.66.1 with Chromium/WebKit, Selenium 4.55.0).
- Whisper podcast transcription (`whisper-cli`) was active on another
  workstream. It was not interrupted or suspended. Tests ran one at a time while
  the Whisper batch continued through episodes.
- Original working directory was not modified. No commit, merge, push, or
  deployment was made.

### Commands run

| Suite | Result |
| --- | --- |
| `node --test tests/frontend/*.test.js` | 422 passed, 0 failed |
| `python -m pytest -q tests/test_security_hardening.py tests/test_lexicon_lx6.py tests/test_lexicon_lx7.py` | 28 passed |
| `python -m pytest -q tests/test_web_app.py` | 82 passed, 55 skipped, 4 subtests passed |
| `python -m pytest -q tests/test_compose.py tests/test_docker_compose.py` | 6 passed |
| `python -m pytest -q tests/playwright` | 86 passed, 1 failed (timing flake, see below) |
| `python -m pytest -q tests/playwright/test_ui_refinement.py` | 5 passed after test fix |
| `python -m pytest -q tests/playwright/test_backup_restore_safety.py` | 5 passed |
| `python -m pytest -q tests/webkit` | 14 passed |
| `python -m pytest -q tests/gui/test_mobile_layout.py::test_reader_settings_sheet_does_not_scroll_horizontally` | 2 passed |
| `python -m pytest -q tests/gui/test_pwa_offline.py` | 3 passed |
| `git diff --check` | clean |

The full Python suite, `python tools/validate.py framework/`, and Docker
production checks were not run: this branch changes no framework, CKL, or
Docker build files beyond the documented compose environment cleanup.

### Verified defect and fix

- `tests/playwright/test_ui_refinement.py` clicked
  `[data-testid="backup-readable-export"]` while its containing `<details>`
  element was closed. The control is intentionally in the explicit "Readable
  JSON backup (not encrypted)" details section, so the button was not visible
  or clickable. The test now opens that details summary before clicking.
  The test passed after the fix; no application code changed.

### Flaky failure noted

- `tests/playwright/test_backup_restore_safety.py::test_restore_dialog_blocks_interruption_and_duplicate_submission`
  failed in the full-suite run and passed on isolated rerun. The test is not
  changed in this branch. It mocks a 500 ms restore and asserts a fixed 100 ms
  timing window, so CPU pressure from the concurrent Whisper workload can let
  the restore finish before the assertion. It passed alone and in a fresh
  `test_backup_restore_safety.py` run.

### Browser acceptance checks

A temporary Playwright harness (not committed) ran against the worktree app.

- **Layout at desktop and mobile sizes (Chromium and WebKit):** checked at
  1440x900 and 390x844. The onboarding dialog and the Data & Backup settings
  section had no horizontal overflow. The exact required guidance text is
  present, all three onboarding choices are visible and inside the viewport,
  skipping marks onboarding complete, and the Data & Backup summary, counts,
  actions, encryption status, and readable JSON details fit within the
  viewport. Screenshots were captured and reviewed.
- **Encrypted export and cross-device restore (Chromium and WebKit):** in one
  browser profile, Back Up Now asked for a new passphrase and downloaded a
  `plaisio-backup` file with `encrypted: true`, no readable note body, a KDF
  salt with 310,000 iterations, and a cipher IV. The status message said the
  encrypted backup was downloaded and the last-backup line said the encrypted
  backup file was downloaded. In a separate browser process with no original
  keys or local storage, the file restored the note and preferences using only
  the passphrase. A wrong passphrase was rejected with no data written and no
  restore dialog opened.
- **Automatic folder backup and failure handling (Chromium):** with an
  in-memory directory handle injected into the real page UI (not committed),
  folder selection stored the handle, a local change triggered a debounced
  encrypted folder backup, the written file passed integrity verification, and
  the UI reported "saved to Acceptance Folder" and "External backup saved to
  Acceptance Folder", not "downloaded". A simulated interrupted write
  (QuotaExceededError) left the previous backup files intact with no `.partial`
  file and showed a failure status. A simulated read-back mismatch failed
  verification without reporting success. A later verified write succeeded.
  Permission denial refused the backup, showed the reconnect control, and set
  the automatic-backup status to "Reconnect needed". Reconnecting restored
  access and completed the pending backup. Restore created a recovery snapshot
  containing the previous notes, and a restore merged the new note while
  keeping existing data.
- **Service worker upgrade data retention (WebKit):**
  `test_webkit_existing_pwa_upgrade_preserves_api_cache_and_personal_data`
  passed. An existing personal note and API cache survived the upgrade to
  `bhf-shell-v92` / `bhf-static-v92`, and old v75 caches were removed.
- **Status message distinction:** folder writes are only reported after
  read-back verification and use "saved to" wording; browser downloads use
  "downloaded" wording; verification failures never show a success message.

### Manual checks that need a physical iPhone or iPad

WebKit automation runs in a desktop browser engine with a mobile viewport. It
does **not** verify native iOS Files integration. Check these on a real
iPhone/iPad:

1. Add PLAISIO to the Home Screen, open the installed PWA, and confirm Back Up
   Now requests the passphrase and downloads an encrypted `.bhfbackup` file.
2. Confirm the iOS download/Files flow opens the native Files picker and the
   file can be saved to iCloud Drive or On My iPhone.
3. Tap Restore from Backup in the installed PWA, choose the `.bhfbackup` file
   through the native Files picker, enter the passphrase, and confirm the note
   and preferences restore.
4. Confirm the Data & Backup screen states that automatic folder backups are
   unavailable in the restricted iOS browser and offers manual encrypted
   download instead.
5. Confirm a service worker update from a previously installed PWA keeps local
   notes and that the app remains usable after iOS storage pressure.

These steps remain unverified until run on physical iOS/iPadOS hardware. Do
not claim native iOS Files compatibility from WebKit automation alone.

Remaining desktop manual checks: selecting and revoking permission on a real
operating-system folder through the real browser directory picker, pruning
history in a real folder, and clearing local browser data to confirm
cross-device restore in real Safari/Chrome profiles.

## Test updates for the replacement behavior

- Updated existing frontend/backend assertions for Data & Backup headings,
  new backup hooks, removed Cloud Sync hooks/CSP origins, and cache version
  `v92`.
- Updated WebKit tests to seed the optional onboarding marker so production-like
  test sessions are not blocked by the first-run dialog; the blocked-storage
  test relies on onboarding skipping when localStorage is unavailable.
- Updated the Selenium mobile layout selector to the new backup details element.

## Outstanding checks and risks

Not run on this branch:

- Full Python test suite and `python tools/validate.py framework/` (no
  framework/CKL changes in this task; CKL integrity checks still apply to
  repository changes if run by review).
- Production Docker checks and the release regression gate (run by the pull
  request workflow).

Remaining manual checks:

- Physical iPhone/iPad native Files flows listed above.
- Real operating-system folder picker, real permission revocation, real folder
  history pruning, and cross-device restore in real Safari/Chrome profiles.

Known flake:

- `tests/playwright/test_backup_restore_safety.py::test_restore_dialog_blocks_interruption_and_duplicate_submission`
  failed once in the full run under CPU load and passed on isolated reruns.

Outstanding risks:

- Existing cloud-stored vault migration depends on the user exporting the old
  `.bhfvault` file through the provider; no automated provider access is
  possible or intended.
- Directory handle persistence and permission prompts are browser-specific.
  They were verified with an injected in-memory handle in Chromium, not with
  the real operating-system folder picker.
- Native iOS Files integration remains unverified until tested on physical
  hardware.
