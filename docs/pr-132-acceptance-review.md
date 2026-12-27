# PR #132 Acceptance Review: Third-Party GitHub Translation Import

Date: 2026-12-26
Branch: `feature/third-party-translation-import`
Target: `preview` (not merged or promoted to `master`)

> Post-merge update: the importer now shows an **Import** button for every
> pinned catalog source after the lawful-use acknowledgment. Unverified
> sources keep their `unverified` licensing metadata and are not presented as
> officially licensed. The PR #132 evidence below records the state reviewed
> at merge.

## Scope Reviewed

The review covered the metadata-only English catalog, the GitHub import dialog,
browser downloads, provenance and device-local storage, source URL validation,
import concurrency, failure cleanup, desktop/mobile UI, offline reading,
translation removal, and device-local isolation.

## Real Browser Download Verification

A Chromium browser running the PLAISIO app imported all four directly eligible
translations from their pinned `raw.githubusercontent.com` URLs at commit
`61622da8959f66266a977e50effd9534e9093384`, with no download route mocks. Each
response returned HTTP 200, and the saved records were read back from IndexedDB.

| Translation | Source file | Bytes | SHA-256 | Books | Chapters | Verse elements | Stored ID/name |
| --- | --- | ---: | --- | ---: | ---: | ---: | --- |
| BSB | `EnglishBereanBible.xml` | 4,913,893 | `af597f8f0bd1676eb03515ea9cde5209e3987bc127eb81e0978707ed4c04a30c` | 66 | 1,189 | 31,086 | `BSB` / Berean Standard Bible |
| Darby | `EnglishDarbyBible.xml` | 5,277,597 | `7e86f1a94c72a1beb5cc83faca9487014a5cc9ae60c8ec7d5c786b4eb6aea7b5` | 66 | 1,189 | 31,167 | `DARBY` / Darby Bible (1890) |
| TYN | `EnglishTyndale1537Bible.xml` | 5,373,317 | `a94793fe076b316a7bdac1c1f093c1ec16acb0adc49c0395f970b72c0349800a` | 66 | 1,189 | 31,102 | `TYN` / Tyndale–Matthew Bible (1537) |
| YLT | `EnglishYLTBible.xml` | 5,250,341 | `7471536f5aea1eab8e12ffe670c1e3e69e8cf8cf8ec53d7a2527ecf8fc997319` | 66 | 1,189 | 31,102 | `YLT` / Young's Literal Translation (1898) |

All four book sequences are numbered 1–66 in canonical order. The stored
records contained the pinned source URL, source revision, source filename,
attribution, copyright, third-party flag, `device_local: true`,
`origin: github_import`, and a per-import token. Each import matched the
catalog expected counts (66 books, 31,000–31,200 for BSB/TYN/YLT, 31,000–31,300
for Darby). No page errors occurred.

## Authoritative Identity, Coverage, and Permission Evidence

The review did not rely only on XML copyright attributes.

- **BSB**: The Berean Bible terms page (<https://berean.bible/terms.htm>) states
  that the Berean Bible and Majority Bible texts were dedicated to the public
  domain on April 30, 2023, with all uses freely permitted. The licensing page
  (<http://berean.bible/licensing.htm>) says licensing is not required. The
  source XML root identifies "English Berean Standard Bible (BSB)" and matches
  BSB wording such as John 1:1 and John 3:16. The 31,086 count reflects the
  modern critical-text verse omissions (for example Matthew 17:21) and fits the
  catalog range.
- **Darby**: The 1890 Darby Translation is public domain. BibleGateway
  (<https://www.biblegateway.com/versions/Darby-Translation-Bible>), eBible's
  public-domain list (<https://ebible.org/Scriptures/copyright.php>), the
  Digital Bible Society record (<https://dbs.org/bibles/ENGDBY>), and the
  Internet Archive record confirm the 1890 publication and public-domain
  status; J. N. Darby died in 1882. The text matches Darby wording (for example
  John 1:1 and John 3:16).
  The pinned XML contains 65 placeholder `***` verse entries used for verse
  numbering alignment. The effective text verse count is 31,102; the imported
  count of 31,167 includes those placeholders and remains within the catalog
  expected range.
- **TYN / Matthew Bible**: The complete 66-book 1537 English Bible is the
  Matthew Bible, compiled by John Rogers under the pseudonym Thomas Matthew
  from William Tyndale's Pentateuch, historical books, and New Testament plus
  Miles Coverdale's remaining Old Testament books. Library catalogs and
  histories confirm this composite identity (for example
  <https://find.library.upenn.edu/catalog/9918782973503681>,
  <https://collections.museumofthebible.org/artifacts/9555-matthew-bible-first-edition>,
  and <https://www.cambridge.org/us/universitypress/bibles/the-translation-of-william-tyndale>).
  The text is public domain because it was published in 1537. The catalog name,
  attribution, and eligibility reason were corrected from "Tyndale Bible" to
  "Tyndale–Matthew Bible" and now name Tyndale, Coverdale, and Rogers.
- **YLT**: Young's Literal Translation was published in 1862/1887/1898; Robert
  Young died in 1885. eBible's public-domain list, the edition details at
  <https://freely-given.org/OBD/YLT/details.htm>, and the source root metadata
  identify the 1898 public-domain edition. The text matches YLT wording such as
  John 1:1 and John 3:16.

All copyrighted or unresolved catalog entries remain metadata-only with
`import_eligibility: "unverified"`. The repository still has no license file,
and its general README statement is not treated as redistribution permission.

## Source URL Validation Hardening

The browser helper now enforces all of the following before a catalog entry can
be used or before provenance is built:

- Approved repository URL: `https://github.com/Beblia/Holy-Bible-XML-Format`
- Approved pinned revision: `61622da8959f66266a977e50effd9534e9093384`
- Approved raw origin: `https://raw.githubusercontent.com`
- Exact repository path `/Beblia/Holy-Bible-XML-Format/<revision>/`
- Exact expected filename for each approved translation identifier, with no
  query string, fragment, alternate host, alternate repository, alternate
  revision, or alternate filename
- Exact source page URL when present

New frontend tests reject alternate repositories, HTTP repository URLs,
alternate revisions, alternate filenames, unknown identifiers, alternate raw
hosts, swapped filenames, query strings, alternate repository paths, and
unapproved source page URLs.

## Import Concurrency and Failure Cleanup

The import flow now:

- Claims a synchronous in-page in-flight operation and sets the busy state
  before any asynchronous catalog lookup, storage read, or download.
- Uses the Web Locks API (`navigator.locks`) with an `ifAvailable` exclusive
  lock across tabs, with a localStorage lease fallback for browsers without Web
  Locks. A second tab receives a clear "another tab" message and starts no
  download.
- Tracks a dialog session token. Closing the dialog aborts an in-progress
  download, stale progress or error messages cannot overwrite a reopened
  dialog, and a closed dialog cannot start a storage write after the download
  has finished.
- Re-checks installed state and existing records under the lock before writing.
- Writes a per-import token into the stored provenance and cleans up only
  records carrying that token if storage fails. Cleanup cannot delete a
  pre-existing or concurrently written record.

New Playwright coverage verifies rapid duplicate click events cause one
download, close/reopen aborts and writes no partial record, and a second tab is
blocked while the first tab holds the import lock.

## World English Bible Investigation

See [World English Bible integration proposal](world-english-bible-proposal.md).
The official eBible.org public-domain license evidence, candidate package
formats, observed counts, checksum pinning approach, parser needs, CSP change,
and open risks are documented there. No WEB implementation was added to
PR #132.

## UI, Offline Reading, Removal, and Device Isolation

Playwright Chromium and WebKit tests passed:

- Desktop import dialog: manual import section, GitHub section, disclaimer,
  required confirmation, search, installed/unverified states, keyboard
  Escape/Tab behavior.
- Mobile viewport 390×844: dialog fits the viewport, no horizontal overflow,
  and the translation list scrolls.
- Direct import: provenance, offline chapter response from IndexedDB, reload
  persistence, malformed XML/429/network failures without partial records,
  storage quota failure cleanup, and removal of both dataset and offline
  response.
- Offline reading: with `**/api/bible/**` blocked, a reloaded reader still
  served the imported chapter from IndexedDB.
- Device-local isolation: a separate browser context had no imported record,
  no reader translation option, and an available import button instead of an
  installed badge.
- Real browser import of BSB, Darby, TYN, and YLT: all four imported, then each was
  removed; the dataset and offline response were absent after each removal.

## Local Verification Commands

- `node --test tests/frontend/*.test.js` — 326 passed.
- `.venv/bin/python -m pytest -q tests/test_github_translation_catalog.py tests/test_security_hardening.py tests/test_translation_catalog.py tests/test_translation_registry.py tests/test_translation_settings.py tests/test_vercel_packaging.py`
  — 49 passed, 8 subtests passed.
- `.venv/bin/python -m pytest -q tests/playwright/test_github_translation_import.py tests/webkit/test_github_translation_import.py`
  — 8 passed (7 Playwright Chromium, 1 Playwright WebKit).
- Real browser import acceptance script (temporary, not committed) imported and
  removed BSB, Darby, TYN, and YLT from the pinned raw GitHub URLs with no
  download mocks.
- `git diff --check` — clean. No XML files or generated data added.

## Remote CI

Required checks for PR #132 are verified in the PR check run. The final
acceptance comment records the completed statuses for the reviewed commit.
