# World English Bible Integration Proposal

Status: investigation only. PR #132 does not implement this integration.

## Official Source and Permission

The World English Bible (WEB) is published by eBible.org as a public-domain
modern English translation. The official edition details and license pages are:

- <https://ebible.org/details.php?id=eng-web> — World English Bible Classic
- <https://ebible.org/details.php?id=engwebp> — World English Bible Updated
  (Protestant, 66 books, no Deuterocanon)
- <https://ebible.org/eng-web/webfaq.htm> — public-domain dedication and edition
  differences
- <https://ebible.org/publicdomain.htm> — public-domain policy

eBible.org states: "The World English Bible is in the Public Domain. That means
that it is not copyrighted. However, 'World English Bible' is a Trademark of
eBible.org." The FAQ adds that the public-domain status may be relied on for
publication and that the text has been published since 1997 with a consistent
public-domain dedication. Attribution to Michael Paul Johnson and contributors
should be preserved. Modified text must not be called the World English Bible.

## Recommended Edition

Use the Protestant 66-book edition (`engwebp`, abbreviation WEBP) for parity
with the 66-book PLAISIO catalog. It omits the Deuterocanon/Apocrypha. The
Classic edition (`eng-web`) includes Deuterocanon/Apocrypha and would need a
canon policy decision before import.

## Reviewed Download Packages

All observations below were made on 2026-12-26 from the official eBible.org
URLs. No package was committed.

| Package | SHA-256 | Observed contents |
| --- | --- | --- |
| <https://ebible.org/Scriptures/engwebp_vpl.zip> | `5f81ef341eb4e8306a33b4a56a56b6439000d7174aceedac5729a9f433ebb868` | `engwebp_vpl.xml` uses a flat `<verseFile><v b="GEN" c="1" v="1">` verse list. It contains 66 books and 31,103 verses. |
| <https://ebible.org/Scriptures/engwebp_usfx.zip> | `b6ad113bfd1e97354645a7f41e8c4d2ea2fdc1bf8a663da4b34bfe1f368c60fb` | `engwebp_usfx.xml` uses USFX milestone markup. Its metadata says "Bible without Deuterocanon", but the downloaded archive contains 81 book elements, including Deuterocanonical books plus front matter and glossary. It must not be imported without strict 66-book filtering. |
| <https://ebible.org/Scriptures/engwebp_readaloud.zip> | `4a5edf16a23c385e0e0d089869aa5c711b6db994523c296ff98d460dab149b39` | Reading script with verse numbers stripped. Not suitable for a verse-based reader. |

The VPL XML package is the smallest parsing change: a small browser adapter can
map SIL book codes to PLAISIO canonical book names and assemble the flat verses
into the existing nested dataset. The USFX package requires milestone parsing
and strict canon filtering. The packages are ZIP files, so browser-side
decompression support (for example `DecompressionStream`) must be verified in
Chromium and WebKit before choosing a ZIP package.

## Proposed Integration Steps

1. Add a reviewed catalog source for eBible.org with a new provider label, for
   example `ebible`, and an entry for `webp`. Keep the approved repository and
   filename allowlist pattern from the GitHub catalog.
2. Pin the download by official HTTPS URL, retrieval date, expected filename,
   and reviewed archive SHA-256. The browser should verify the SHA-256 before
   parsing. Because eBible.org packages are updated, a changed checksum must
   fail closed until a reviewed catalog update approves it.
3. Extend the Content Security Policy `connect-src` allowlist only with the
   exact approved eBible.org origin. Do not proxy the download through PLAISIO.
4. Add a browser-side VPL XML adapter that maps the 66 SIL book codes, requires
   66 books and the reviewed verse-count range, and reuses the existing
   device-local storage, lawful-use confirmation, provenance fields, removal,
   and offline reading path.
5. Keep the third-party and public-domain notices, attribution, trademark
   notice, and source evidence URLs in the catalog entry and docs.
6. Add tests for catalog origin/revision/checksum/filename validation, parser
   fixtures, mocked download success/failure, UI state, removal, offline
   reading, and device-local isolation.

## Not in Scope for PR #132

PR #132 does not add the WEB download, parser, catalog entry, CSP origin, or UI
changes. This proposal records the official source, permission evidence,
package observations, and integration requirements for a separate reviewed
change.
