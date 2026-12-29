# Reader accessibility and appearance refinements

This delivery adds desktop Study Companion minimize/restore, an accessible native
font dropdown with five self-hosted OFL fonts, and a 15-48 px Scripture font
size range. It keeps existing `bhf-reader-appearance` preference identifiers and
saved values unchanged, and retains Reset defaults.

## Study Companion minimize and restore

- The Study Companion header has a desktop `Minimize` control. The existing
  `BHFStudyCompanion` state controller now includes a `minimized` state, remembers
  whether it came from `study` or `full`, and restores that state.
- When minimized on desktop, the Study Companion panel is hidden, the reader
  layout becomes a single column with a centered `min(100%, 960px)` reading
  column, and the reader toolbar sticks at the top with a visible
  `Restore Study Companion` control.
- Chapter, verse, translation, selection, and the visible reading anchor are
  retained through `BHFReader.captureReadingAnchor` and
  `BHFReader.restoreReadingAnchor`.
- Mobile behavior is preserved: the desktop minimize and restore controls are
  hidden below 901 px, and existing mobile sheet states (`closed`, `peek`,
  `study`, `full`) continue to work.

## Font selection and size

The Reading Appearance dialog uses a native `<select>` with the original four
options first, followed by five bundled fonts:

| Option | Bundled files | License |
| --- | --- | --- |
| Literata | regular, italic WOFF2 | SIL OFL 1.1 |
| Source Serif 4 | regular, italic WOFF2 | SIL OFL 1.1 |
| Lexend | regular WOFF2 | SIL OFL 1.1 |
| Atkinson Hyperlegible | regular, italic WOFF2 | SIL OFL 1.1 |
| OpenDyslexic | regular, italic WOFF2 | SIL OFL 1.1 |

Upstream repositories, pinned releases or commits, retained license notices,
and character-coverage notes are recorded in
[`bhf_web/static/fonts/README.md`](../bhf_web/static/fonts/README.md). Fonts are
self-hosted under `/static/fonts/`; no third-party font CDN is contacted.

Measured payload:

- 9 WOFF2 files: **613.6 KiB** (628,316 bytes, about 0.60 MiB).
- Files including required license notices: **635.2 KiB** (650,438 bytes).
- Only the selected font family is requested by the browser.
- The service worker precaches all 9 versioned WOFF2 URLs plus `fonts.css` for
  offline PWA use.

The Scripture font-size range is **15-48 px** with the existing **18 px**
default, a visible numeric output, keyboard-operable slider, and 44 px
increment/decrement buttons. Line spacing and the live preview remain. Font or
size changes capture and restore the visible reading anchor, including after the
selected webfont finishes loading.

Preferences apply only to Scripture reading text and the appearance preview.
Hebrew, Aramaic, and Greek text falls through the font stack to installed script
fonts and generic serif/sans-serif fallbacks. Lexicon interlinear rendering is
unchanged.

The choices are presented as personal reading preferences. Neither the UI copy
nor the font documentation claims that a font treats dyslexia or guarantees a
reading result.

## Cache and offline changes

- Shell cache version: `v89` (`bhf-shell-v89`, `bhf-static-v89`).
- Versioned reader asset key: `20261228reader1` for `style.css`,
  `styles/fonts.css`, `styles/reader.css`, `styles/companion.css`,
  `styles/utilities.css`, `reader-appearance.js`, `htmx-lite.js`, and
  `study-companion.js`.
- Core offline manifest adds `styles/fonts.css` and all 9 WOFF2 files.
- `docs/web-pwa.md` records the cache and footprint changes.

## Screenshots

All screenshots were captured with Playwright Chromium and visually inspected:

- [Desktop Study Companion expanded](screenshots/reader-accessibility/reader-01-desktop-companion-expanded.png)
- [Desktop Study Companion minimized](screenshots/reader-accessibility/reader-02-desktop-companion-minimized.png)
- [Expanded font dropdown](screenshots/reader-accessibility/reader-03-expanded-font-dropdown.png)
- [OpenDyslexic reading appearance](screenshots/reader-accessibility/reader-04-opendyslexic-reading.png)
- [Atkinson Hyperlegible reading appearance](screenshots/reader-accessibility/reader-05-atkinson-hyperlegible-reading.png)
- [Scripture at 48 px on desktop](screenshots/reader-accessibility/reader-06-scripture-48px-desktop.png)
- [Scripture at 48 px on mobile](screenshots/reader-accessibility/reader-07-scripture-48px-mobile.png)

The native select popup is rendered by the operating system and is not captured
by page screenshots, so the expanded-dropdown screenshot temporarily exposes the
same option list in-page for inspection.

## Verification

Focused coverage added:

- `tests/frontend/reader-accessibility-refinements.test.js`: font IDs/labels,
  15-48 px limits, saved-preference preservation, font readiness, dropdown
  markup, minimize/restore state wiring, self-hosted fonts and licenses, service
  worker/offline manifest keys, visible focus, and 44 px targets.
- `tests/playwright/test_reader_accessibility_refinements.py`: desktop
  minimize/restore context and reading-position retention, dropdown and font
  behavior, persistence across reload/chapter/translation/reader mode,
  responsive layouts at 320, 375, 390, 768, and 1440 px with 48 px Scripture,
  200% zoom-equivalent viewport, light/dark themes, keyboard focus, 44 px
  targets, mobile navigation, Word Study interlinear, and offline PWA font
  loading.

Targeted regression commands run during delivery:

- `node --test tests/frontend/*.test.js` — 385 passed.
- `pytest tests/test_web_app.py tests/test_lexicon_lx6.py tests/test_lexicon_lx7.py tests/test_github_translation_catalog.py tests/test_narrative_explorer_ui_config.py` — 107 passed, 55 skipped.
- `pytest tests/playwright/test_reader_accessibility_refinements.py` — 5 passed.
- `pytest tests/playwright/test_lexicon_lx7.py tests/playwright/test_github_translation_import.py` — 25 passed.
- WebKit mobile refinement, PWA upgrade, research visibility, and translation import tests — 7 passed.
- Selected Selenium GUI appearance, responsive, companion, reader-mode, and PWA
  tests — 21 passed after updating the old radio-button assertion.

The repository's full release workflow is run by CI on the pull request; this
delivery does not merge or promote to `master`.
