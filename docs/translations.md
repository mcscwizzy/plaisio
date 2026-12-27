# Translation Workflow

PLAISIO uses one curated translation catalog. ASV and KJV are server-side bundled
datasets; user-imported translations are parsed and stored only in the browser
device's IndexedDB.

## What Ships With PLAISIO

- ASV and KJV are bundled Bible translations.
- ASV lives at `bhf_agent/data/asv_bible.json`.
- KJV lives at `bhf_agent/data/kjv_bible.json`.
- ASV and KJV are public domain in the United States.
- Both translations are always available offline with no setup.

## What Can Be Installed

Only translations listed in the curated catalog can appear in the UI. Bundled
translations are immediately available in the reader; other translations must
be installed or imported first.

- Only ASV and KJV are stored or served by the PLAISIO server.
- Copyrighted translations in the managed catalog remain license-required
  entries and are not downloaded through PLAISIO servers.
- A public GitHub repository does not by itself prove that a translation is
  legally redistributable.
- Users may privately import lawfully obtained XML files for personal offline
  use on their own device. In the GitHub import section, each listed source
  has an **Import** button that downloads directly from GitHub after the
  lawful-use acknowledgment. The browser parses the XML; the file is not
  uploaded to PLAISIO and is not available to another browser or user.

## Import Bible Dialog

Open **Import Bible** from the reader toolbar, the mobile translation controls,
or the library settings panel. The dialog has two tabs and opens on **From
GitHub** by default. The manual XML upload is in the **Upload XML** tab.

On mobile, the dialog is a bottom sheet with a persistent close button, one
scrolling body, iOS safe-area padding, and 44px minimum touch targets. The app
dock sits behind the dialog overlay.

### 1. From GitHub (default tab)

This tab lists English XML sources from the third-party
[Beblia/Holy-Bible-XML-Format](https://github.com/Beblia/Holy-Bible-XML-Format)
repository. The search field and translation list show immediately.

- Each compact row shows the abbreviation, the full name, and an **Import**
  button or its installed state.
- Expand **Details** on a row to see "Source: GitHub · Third-party resource",
  edition, copyright, attribution, source file name, pinned source revision,
  and the **View source file** link.
- **Source details** holds the GitHub icon, the repository link, and the
  third-party source note.
- The footer reads: "Imported translations are stored on this device only."
- Unverified sources show an **Import** button too, and their licensing status
  stays internal metadata.

Before the first GitHub import in a browser session, PLAISIO shows a
confirmation panel with the full disclaimer: "PLAISIO supports XML imports but
does not endorse, host, distribute, or provide support for third-party
translation resources; users are responsible for obtaining translations
lawfully." The panel also requires the confirmation: "I confirm that I have the
right to use the translation I import on this device." After the user confirms,
later GitHub imports in the same session do not repeat the panel. PLAISIO does
not present unverified sources as officially licensed.

### 2. Upload XML

This is the manual, device-local import path.

1. Enter a translation name. It becomes the translation identifier.
2. Choose an XML file from the device.
3. Confirm: "I confirm that I obtained this XML file lawfully and have the right
   to use it on this device."
4. Select **Import Bible**.

The browser parses the XML and stores the normalized dataset in IndexedDB. No
XML bytes or parsed text are sent to the PLAISIO server. The imported
translation appears in the available translations list, becomes selectable in
the reader, and remains device-local.

## GitHub Catalog and Eligibility

The GitHub catalog metadata lives at
`bhf_web/static/data/translations/github-english-translations.json`. It contains
metadata only; it never contains Bible text. Each entry records:

- Stable translation identifier and abbreviation
- Display name, language, and verified edition where the source states one
- GitHub repository URL, direct XML source URL pinned to a source revision, and
  source file name
- Copyright and attribution metadata copied from the source XML where present
- Import eligibility status and the reason for that status

The repository is audited at commit
`61622da8959f66266a977e50effd9534e9093384` (28 English XML files). The catalog
pins raw GitHub URLs to that commit so the imported source revision is stable.
The repository has no license file. Its README says to use the files at your
own discretion, but that general statement does not establish permission to
copy or redistribute copyrighted translations.

The catalog keeps internal licensing metadata for every entry:

- `import_eligibility: "eligible"` marks sources verified as public domain in
  their own source metadata. ASV and KJV are eligible, but both are already
  bundled with PLAISIO, so they show an installed state. Berean Standard Bible
  (BSB), Darby Bible (1890), Tyndale–Matthew Bible (1537, Tyndale and Coverdale
  texts), and Young's Literal Translation (1898) show an **Import** button.
- `import_eligibility: "unverified"` marks sources whose license or
  redistribution permission has not been established. These entries also show
  an **Import** button. Selecting it downloads the pinned XML only after the
  user confirms the lawful-use acknowledgment, and stores the unverified
  status with the imported record.

PLAISIO does not present unverified sources as officially licensed or public
domain. The source copyright and attribution metadata stays visible and is
stored with the imported record. PLAISIO does not assume that public
availability on GitHub grants redistribution permission.

The pinned source files were checked against their published text and external
public-domain evidence, not only XML metadata. The Darby source file contains
65 placeholder `***` verse entries that preserve verse numbering, so it
imports 31,167 verse elements (31,102 with text). The 1537 complete English
file is the Matthew Bible, a composite of Tyndale and Coverdale texts. See the
[PR #132 acceptance review](pr-132-acceptance-review.md) and the
[World English Bible proposal](world-english-bible-proposal.md).

## Direct GitHub Import Flow

When the user confirms the lawful-use panel and selects **Import** for any
listed translation:

1. The browser downloads the pinned XML file directly from
   `raw.githubusercontent.com`. PLAISIO does not use a backend proxy.
2. The dialog shows download progress and then validation and save status.
3. The browser validates the download before storing it: HTTP status, download
   size limit (25 MB), download timeout (120 seconds), well-formed XML,
   readable books and verses, and expected book and verse counts where the
   catalog defines them.
4. The existing device-local XML import pipeline normalizes the dataset.
5. The normalized dataset is stored in the browser's IndexedDB. Source
   attribution and provenance are stored with it: repository URL, pinned source
   URL, source file name, source revision, copyright, attribution, internal
   import eligibility status, and import time.
6. The translation is added to the available translations list, selected for
   the reader, and announced to the app.
7. The dialog shows a clear success or failure message.

Existing translations are never silently overwritten:

- If the identifier is already installed, PLAISIO reports that it is installed.
- If the same identifier exists from a different source, PLAISIO reports the
  identifier conflict and keeps the existing record.
- If the same source is already imported, PLAISIO reports the duplicate and
  keeps the existing record.

If direct download is unavailable, the manual XML import section stays
available.

## Privacy and Data Boundaries

PLAISIO does not:

- Host third-party Bible translation files.
- Bundle third-party translation text in the application.
- Commit third-party XML files to Git.
- Proxy or redistribute translation downloads through PLAISIO servers.
- Upload imported translation text to PLAISIO infrastructure.
- Include imported translation text in telemetry or application logs.
- Synchronize imported translation text to cloud services.

The Content Security Policy allows browser connections to
`https://raw.githubusercontent.com` for this user-initiated download only.
Imported translations stay device-local. They are not part of offline snapshots
and are not synced to the server. Clearing browser site data removes them.
Clearing rebuildable offline caches preserves device-imported translations.

## Server Storage

The default storage root is `.bhf-data/translations/`. It contains only bundled or
server-managed translation data; the web application does not upload or store
user-imported XML files there.

Environment override:

- `BHF_TRANSLATIONS_PATH`

Bundled files are stored as:

- `.bhf-data/translations/kjv.json`
- `.bhf-data/translations/kjv.metadata.json`

The JSON file is the normalized Bible dataset. The metadata file records source
and validation details, including SHA-256 hashes, counts, source URL, and
license status.

## Supported XML Shape

PLAISIO accepts a nested Bible XML structure, including Beblia exports:

- A root element containing book elements.
- Book elements named `book` or `biblebook`.
- Book identity from `bname`, `name`, `book`, `osisID`, or a positive book
  number (`bnumber`, `number`, `n`, or `id`).
- Chapter elements named `chapter`.
- Chapter numbers from `cnumber`, `number`, `n`, or `id`.
- Verse elements named `verse` or `vers`.
- Verse numbers from `vnumber`, `number`, `n`, or `id`.
- Verse text taken from the element text content.

A UTF-8 byte order mark at the start of the file is accepted. The installer
normalizes the parsed result into PLAISIO's internal JSON structure with book,
chapter, and verse ordering preserved. Files that are not well-formed XML or
contain no readable books and verses are rejected before storage.

## Translation Selection, Removal, and Offline Availability

- Imported translations appear in the translation selector and reader
  translation list.
- Open **Manage translations** to select a translation, set it as the default,
  or remove it.
- Removing an imported translation deletes its device-local dataset and offline
  response. If it was selected, the reader falls back to the configured default
  or bundled translation.
- Imported translations remain available offline. The reader and search use
  the stored device dataset through IndexedDB.
- The service worker caches the app shell and the catalog metadata. Imported
  translation text remains in device storage.

## Source Notice and Attribution

PLAISIO does not maintain third-party translation repositories. A downloaded
translation is third-party content even when it is public domain. Imported
records keep their source URL, revision, copyright, attribution, and internal
import eligibility metadata so the reader can identify them as device-local
third-party resources rather than officially distributed or supported PLAISIO
translations. PLAISIO does not present unverified sources as officially
licensed.

For protected imports, PLAISIO shows a private-use notice and keeps the imported
file local to the current device. Removing the browser app or clearing site data
removes the device-local import.

## Default Translation

- The persisted reader default is `default_translation`.
- Default is ASV.
- The default must point to an installed translation.
- If the configured default is missing, PLAISIO falls back to the bundled
  translation.

## Troubleshooting Import Failures

- **"Could not reach GitHub"** — Check the connection. The browser could not
  make the direct request. The manual XML import section still works.
- **"GitHub is rate limiting requests right now"** — Wait and try again later.
- **"This source file is not available on GitHub"** — The pinned source URL
  returned HTTP 404. Use the source link in the entry or import your own XML.
- **"Bible XML is not well-formed"** — The downloaded file is not valid XML.
  The translation was not stored.
- **"Bible XML contains no readable books and verses"** — The XML shape is not
  supported or contains no usable text.
- **Expected book or verse count error** — The downloaded file does not match
  the catalog validation record, so it was not imported.
- **"larger than the 25.0 MB import limit"** — The source is unexpectedly large
  and was rejected.
- **"The download timed out"** or **"The download was interrupted"** — Retry the
  import.
- **"There is not enough storage on this device"** — Free device storage or
  remove an installed translation, then retry.
- **"A different record with the ID ... is already on this device"** — Remove
  the existing translation with that identifier before importing this source.
- **Catalog does not load** — Select **Retry**, or close the dialog and reopen
  it. The manual XML import remains available.
