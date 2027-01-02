# Local Data & Backup

PLAISIO keeps personal study data local to the browser profile. Data & Backup
lets a person save portable backups to a file or to a folder they choose,
without a PLAISIO account, a PLAISIO sync service, or provider-specific cloud
authentication.

Cloud synchronization belongs to the operating system and the user's chosen
storage provider. The user can select any writable folder, including a folder
managed by iCloud Drive, Microsoft OneDrive, Google Drive, Dropbox, local
device storage, or external storage. PLAISIO only writes files into that folder
when the browser grants persistent filesystem access. It does not connect to or
authenticate against those providers.

## What is backed up

Backups include supported personal user-generated data:

- Notes, including HEAR journal notes.
- Highlights.
- Saved studies and saved passages.
- Personal map studies.
- Reading progress and recent passages.
- Preferences such as theme, reading appearance, translation choice, reader
  mode, reader tabs, speech settings, and Study Companion display preferences.
- Queued portable offline mutation metadata and deletion markers (tombstones).

Backups intentionally exclude:

- Authentication tokens, OAuth credentials, provider credentials, and API keys.
- Browser-specific filesystem handles and browser device secrets.
- Downloaded Bible translations and imported translation files.
- Public research artifacts, study packs, lexicon packs, chapter/search/API
  caches, and other rebuildable application caches.
- Private podcast ingestion data stored under `.bhf-data`.
- Backup scheduling metadata and recovery snapshots stored on the device.
- Dedicated personal research trail records: the current application keeps
  research trails as public read-only content and does not store customer trail
  records in a local personal data store. Saved studies and notes that reference
  research are included through their normal stores.
- A dedicated bookmark store: saved passages and saved studies provide the
  current saving behavior and are included.

Existing plain backup files that used schema version 1 or 2 remain restorable.
Legacy encrypted `.bhfvault` files from the previous Study Vault feature also
remain restorable with their passphrase.

## Backup format and integrity

New backups use the `plaisio-backup` envelope with explicit
`backup_format_version` and `schema_version` values. Each file contains:

- Creation timestamp, app identifier, schema version, and backup format version.
- A stable device identifier and unique backup identifier.
- Portable personal data stores, preferences, and reading progress.
- A SHA-256 integrity digest over the canonical backup content.
- When encrypted, a PBKDF2-SHA256 salt/iteration record and AES-GCM IV and
  ciphertext. The passphrase is never stored in the backup file.

Encrypted folder backups derive an AES-GCM key from the user's passphrase using
PBKDF2-SHA256 with 310,000 iterations. A non-extractable derived key may be
cached in the browser's IndexedDB for automatic backups on that device. Restore
on another device needs only the backup passphrase and the salt recorded in the
backup file; no inaccessible device-specific secret is required.

Backup filenames include the device identifier, a timestamp, and a unique
backup identifier. Each device writes its own files, so multiple devices using
the same cloud-backed folder do not silently overwrite each other's backups.
PLAISIO keeps a bounded rolling history per device (currently five files) and
never prunes another device's files.

Folder writes use a temporary file, read-back verification, and safe
replacement when supported. Backup status updates only after the written file
is verified. Interrupted or failed writes leave pending state intact and do not
modify local study data.

## Backup behavior

Personal study changes save locally immediately. Normal application use never
depends on backup availability.

Automatic folder backups are scheduled by application events rather than
arbitrary periodic timers:

- Personal study data changes are debounced and consolidated.
- Opening PLAISIO with pending changes schedules a backup when folder access is
  available.
- Returning to the application or restoring folder permission checks access
  again.
- **Back Up Now** triggers an immediate manual backup.
- Failed automatic backups retry safely with bounded backoff where appropriate
  and stop for permission, missing-folder, or passphrase problems until the
  user acts.

Pending backup state persists across restarts. Backup generation runs outside
the local save path and prevents concurrent writes. PLAISIO does not rely on
page unload events or unsupported background execution.

## Browser capability differences

### Persistent folder access

Browsers that expose a user-selected persistent filesystem directory API can
remember an authorized folder handle, check folder permission before writing,
detect revoked permission or a missing folder, and offer a reconnect workflow.
Automatic encrypted backups are available only in that environment.

### Restricted browsers and PWAs

Safari, iOS PWAs, and other environments without persistent directory access
keep automatic local saves and provide manual backup:

- **Back Up Now** downloads a portable encrypted backup file that can be saved
  through the operating system's Files interface. The file carries its KDF salt
  and IV, so another device can restore it with only the backup passphrase.
- **Export readable JSON backup** is a separate, explicit option. It writes an
  unencrypted file and shows a privacy notice that anyone with the file can read
  personal data.
- **Restore from Backup** validates and restores a chosen encrypted or readable
  file.
- The optional encrypted vault file controls remain available.
- The settings UI states clearly that automatic external backups are not
  available. It never claims external automatic backups are active, and it does
  not treat browser-origin storage as an independent external backup.

## Restore safeguards

Before restoring a backup, PLAISIO:

1. Checks the file format and JSON structure.
2. Verifies integrity for new format backups.
3. Requests the passphrase and decrypts encrypted backups, or legacy
   `.bhfvault` files.
4. Validates schema compatibility and record contents.
5. Summarizes backup contents and explains merge versus replace behavior.
6. Saves a recovery snapshot of current data on this device.
7. Requires explicit user confirmation before replacing or merging personal
   data.

Corrupted, incompatible, incomplete, duplicate-ID, invalid-ID, wrong-passphrase,
or maliciously constructed files are rejected before personal data is changed.
Merge restores add records and keep newer local records with explicit conflict
copies. Replace restores clear only portable stores present in the backup and
preserve legacy-omitted stores.

## First-time setup

The first-run setup is optional and offers:

1. Start fresh and configure a backup destination.
2. Restore from an existing PLAISIO backup.
3. Continue without an external backup.

Existing users with local personal data or an existing backup marker are not
shown forced onboarding, and their personal study data is unchanged.

## Cloud Sync retirement and migration

Provider-specific OneDrive and CloudKit/Cloud Sync integrations, OAuth flows,
runtime provider environment variables (`BHF_ONEDRIVE_*` and
`BHF_CLOUDKIT_*`), and their disabled UI controls were retired. Shared
encryption, serialization, validation, and local storage utilities are
preserved.

- Existing user-owned files in OneDrive or iCloud are not deleted and access is
  not revoked by PLAISIO.
- To migrate an old cloud-stored encrypted vault, download the `.bhfvault` file
  through the provider's normal file interface and open it with **Restore from
  Backup** or **Open encrypted vault file** using the old passphrase.
- On startup, PLAISIO may remove obsolete local provider token records from the
  device's IndexedDB `vaultSettings` store. Personal study data is not affected.
- Rollback to an older PLAISIO version would show the retired Cloud Sync UI
  again; any old provider connection would need to be reauthorized. Personal
  study data remains in the same local IndexedDB stores.

## Encryption and recovery

Keep the backup passphrase in a password manager. It cannot be recovered by
PLAISIO. Export a backup before changing browsers, clearing site data, or
changing devices.
