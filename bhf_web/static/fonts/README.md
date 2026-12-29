# Self-hosted Scripture reading fonts

These WOFF2 files are reading preferences for PLAISIO's Scripture appearance
dialog. They are not treatments for dyslexia, and they do not guarantee any
reading performance result. Users choose the font that suits them.

All files are bundled unmodified from upstream open-source releases. Each font
is licensed under the SIL Open Font License, Version 1.1. The required
copyright and license notices are kept beside the font files in `licenses/`.

| Dialog option | Upstream source | Pinned version | Files | License |
| --- | --- | --- | --- | --- |
| Literata | https://github.com/googlefonts/literata | Release `3.103` | `literata-regular.woff2`, `literata-italic.woff2` | `licenses/OFL-Literata.txt` |
| Source Serif 4 | https://github.com/adobe-fonts/source-serif | Release `4.005R` WOFF2 archive | `source-serif-4-regular.woff2`, `source-serif-4-italic.woff2` | `licenses/OFL-SourceSerif4.md` |
| Lexend | https://github.com/googlefonts/lexend | Commit `7894f02b2e7eabc48595f1d4eff3b17b48c6e651` | `lexend-regular.woff2` | `licenses/OFL-Lexend.txt` |
| Atkinson Hyperlegible | https://github.com/googlefonts/atkinson-hyperlegible | Commit `1cb311624b2ddf88e9e37873999d165a8cd28b46` | `atkinson-hyperlegible-regular.woff2`, `atkinson-hyperlegible-italic.woff2` | `licenses/OFL-AtkinsonHyperlegible.txt` |
| OpenDyslexic | https://github.com/antijingoist/opendyslexic | Commit `1824da5c0e41dc3e13ffc7f3a636dcaf695d61b7` | `opendyslexic-regular.woff2`, `opendyslexic-italic.woff2` | `licenses/OFL-OpenDyslexic.txt` |

## Asset footprint

- WOFF2 payload: 613.6 KiB across 9 files (about 0.60 MiB).
- Files including license notices: 635.2 KiB (about 0.62 MiB).
- All files are precached by the service worker for offline PWA use.
- Only the selected font's files are loaded by the browser.
- The font sources are self-hosted under `/static/fonts/`; no third-party font
  CDN is contacted, and no reading activity is sent to external font providers.

## Character coverage

The upstream WOFF2 files keep their full upstream character sets, including
Latin accents. Hebrew, Aramaic, and Greek text falls through the font stack to
installed script fonts and generic serif or sans-serif fallbacks. The Lexend
upstream webfont set has no italic file, so browsers use synthesized italic
when needed.
