# PRI10A metadata-only pilot onboarding plans

Status: metadata-only preparation. These plans do **not** add a registry entry,
enable a public source, acquire a transcript, process real transcript text, or
grant any rights. The two sources remain disabled and unpublished. All unknown
facts stay `unknown` or `null` until an owner verifies them and records a rights
decision with an evidence reference and date.

Observed source metadata date: 2026-12-30. Public web pages and feeds can
change; re-check each fact before any registry entry is written.

## Common authorization decisions

Each source needs four separate human decisions before any pilot step that
touches transcript material:

| Decision | Current status | Required owner action |
|---|---|---|
| Acquisition | `unknown` | Obtain written permission or a recorded legal determination for downloading official transcript source bytes. Record scope, evidence reference, date, and decision maker. |
| Processing | `unknown` | Obtain permission for local and AI-assisted research processing of the transcript material. Record scope and limits. |
| Quotation | `unknown` | Decide whether verbatim quotation is denied or allowed. If allowed, record the maximum word count and any attribution requirements. Default remains zero words. |
| Publication | `unknown` | Decide whether derived observations may be published. Record channel, scope, attribution, and review conditions. Do not publish while this is `unknown` or `denied`. |

Public availability of a web page, RSS feed, PDF, or hosted document does not
grant these permissions. A metadata-only catalogue entry can be prepared only
after owner verification, with explicit `unknown`/`null` values and no
transcript-derived observations.

## Forgotten Jesus

| Field | Observed metadata / proposed value | Status |
|---|---|---|
| Proposed source ID | `forgotten_jesus` | Proposal only; not in registry |
| Podcast name | The Forgotten Jesus Podcast | Observed on official Long Hollow page and RSS feed |
| Publisher / copyright holder | Long Hollow Church | Observed in Apple Podcasts/RSS listing; verify exact legal name and copyright notice |
| Hosts | Robby Gallaty, Kandi Gallaty, Adam French | Observed on official show page, Apple Podcasts, and RSS; verify roles before registry entry |
| Official show page | `https://longhollow.com/podcast/the-forgotten-jesus-podcast/` | Observed |
| Alternative official show page | `https://pastorrobbygallaty.com/podcast` | Observed; verify which page is canonical |
| Official RSS feed | `https://rock.longhollow.com/GetChannelFeed.ashx?ChannelId=107&TemplateId=1714&Count=300` | Observed; confirm feed host, retention, and item limit with publisher |
| Official season show notes | `https://longhollow.com/podcast/the-forgotten-jesus-podcast/` links season show-note pages (seasons 1–7 observed) | Observed; verify complete catalogue |
| Episode URL pattern | RSS item links currently point to Long Hollow pages; season show-note pages list per-episode resources | Needs verification per episode |
| Official transcript format | Not confirmed. Official season show notes and discussion guides are linked as PDFs (for example `rock.longhollow.com/Content/*.pdf` and `longhollow.com/wp-content/uploads/...pdf`); no official verbatim transcript link was confirmed in the observed listings. | `unknown`; do not assume show notes are transcripts |
| Other official media | Audio podcast feed; YouTube show channel; discussion-guide PDFs | Observed; do not treat video captions or third-party transcript sites as official transcripts |
| Rights status (all four decisions) | `unknown`; no evidence reference, date, or decision maker | Blocks acquisition, processing, quotation, and publication |
| Attribution text | `null` until publisher supplies required wording | `unknown` |

### Potential adapter requirements

- Start with `GenericRssHtmlAdapter` for RSS discovery and metadata verification.
  The feed is XML RSS; episode identity and date/title/speaker fields need
  per-field verification before registry entry.
- A source-specific adapter is likely required if transcript or show-note
  acquisition uses the season show-note pages or PDFs. The adapter must map
  each season page to episode IDs without inventing guest, speaker, date, or
  transcript links.
- If an official verbatim transcript is confirmed as PDF, the PRI10A raw PDF
  extractor (`pdf-transcript/1.0`, page locators preserved) can normalize it
  after acquisition authorization. If it is HTML or plain text, the existing
  normalizer can handle it after authorization.
- All official hosts must be reviewed before registry entry. The RSS host
  `rock.longhollow.com` and page host `longhollow.com` are separate hosts; do
  not add wildcard hosts.

### Required authorization decisions

1. Confirm the legal rights holder and official contact path. Send a written
   request covering acquisition, local/AI-assisted processing, quotation (word
   limit or denial), and publication.
2. Record each decision separately in the registry review workflow with an
   evidence reference and date.
3. Confirm whether official transcripts exist and their format. Until confirmed,
   keep the pilot metadata-only and do not acquire show-note or discussion-guide
   PDFs as transcripts.

## BEMA Discipleship

| Field | Observed metadata / proposed value | Status |
|---|---|---|
| Proposed source ID | `bema_discipleship` | Proposal only; not in registry |
| Podcast name | The BEMA Podcast | Observed on official site and RSS |
| Publisher / copyright holder | BEMA Discipleship, a ministry of Impact Campus Ministries | Observed on official About/contact and feed description; verify exact legal name and copyright notice |
| Hosts | Marty Solomon, Brent Billings | Observed on official episode pages and feed |
| Official website | `https://bemadiscipleship.com/` | Observed |
| Official RSS feed | `https://bemadiscipleship.com/rss` | Observed; also resolves to `https://feeds.fireside.fm/bema/rss`; confirm canonical feed host and redirect policy |
| Episode URL pattern | `https://bemadiscipleship.com/<episode>` (examples: `/-1`, `/0`, `/396`) | Observed on official episode archive |
| Episode catalogue | Official episode archive and RSS; seasons 1–10 observed, with more than 500 episodes | Count and season structure require verification at onboarding time |
| Official transcript format | Each episode page links **Transcript for BEMA ...** to a published Google Docs document (`https://docs.google.com/document/d/.../pub`); page HTML also links legacy transcripts and study tools. | Observed on official episode page; verify format and completeness for every episode |
| Other official media | Audio MP3 hosted on `aphid.fireside.fm`; presentation/notes PDFs on `bemadiscipleship.s3.us-east-2.amazonaws.com`; Companion links | Observed; presentation/notes PDFs are not assumed to be verbatim transcripts |
| Rights status (all four decisions) | `unknown`; no evidence reference, date, or decision maker | Blocks acquisition, processing, quotation, and publication |
| Attribution text | `null` until publisher supplies required wording | `unknown` |

### Potential adapter requirements

- `GenericRssHtmlAdapter` may cover RSS discovery and metadata, but official
  episode pages are needed to resolve transcript links. A source-specific
  adapter (for example `BemaDiscipleshipAdapter`) is likely required.
- The feed URL `bemadiscipleship.com/rss` redirects or resolves to
  `feeds.fireside.fm/bema/rss`; the allowlist and redirect validation need an
  owner-reviewed decision. Do not add wildcard domains.
- Official transcript links point to Google Docs, a third-party host. The
  existing security policy requires explicit official-host approval before
  fetching a transcript URL. The owner must decide between:
  - approving a narrow, pinned rule for the official Google Docs published
    transcript URLs with redirect and content-type checks; or
  - using operator-assisted authorized local acquisition from those official
    links and recording provenance.
  Do not add `docs.google.com` broadly to `official_hosts` without this review.
- Episodes mix current and legacy transcript links. The adapter must extract the
  canonical transcript URL from each official episode page, preserve metadata
  verification, and fail closed when a link is missing or ambiguous.
- Published Google Docs output is HTML/plain text; the existing HTML/text
  normalizer applies after authorization. PDFs linked for presentations or
  Companion material must not be treated as transcripts without confirmation.

### Required authorization decisions

1. Contact BEMA Discipleship through the official contact page
   (`https://www.bemadiscipleship.com/contact`) and confirm the legal rights
   holder, copyright terms, and whether Impact Campus Ministries must also
   approve.
2. Request written decisions for acquisition, local/AI-assisted processing,
   quotation (word limit or denial), and publication. Ask specifically whether
   official Google Docs transcript links may be fetched and processed.
3. Record each decision separately with an evidence reference and date. Keep the
   pilot metadata-only until all four decisions and the third-party transcript
   host decision are recorded.

## Pilot entry checklist after owner approval

- [ ] Owner records verified registry metadata with unknown fields explicit.
- [ ] Owner records acquisition, processing, quotation, and publication
      decisions with evidence references and dates.
- [ ] Registry validation passes; existing Naked Bible artifacts and CKL remain
      unchanged.
- [ ] Owner enables the source only in the private Research Console draft
      workspace, not in the public source registry.
- [ ] Bounded metadata discovery runs first; dry-run shows zero writes.
- [ ] Authorized transcript acquisition and processing run in bounded batches.
      Same-URL refresh uses `run_refresh` with checksum revalidation; changed
      content creates new revisions and retains earlier revisions.
- [ ] Accepted observations remain draft/pending/publication-ineligible until
      human review and publication gates pass.
- [ ] No public artifact or runtime source enablement is created while rights
      are unknown or denied.

## Explicit non-actions in PRI10A

- No Forgotten Jesus or BEMA transcript, show-note PDF, presentation PDF, or
  Google Docs page was downloaded or processed.
- No real source was added to `bhf_web/data/podcast_public_sources.json`,
  `tools/research_console/demo_data/registry.json`, or any registry fixture.
- No public source was enabled and no synthetic observation was published.
