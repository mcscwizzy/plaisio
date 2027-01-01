# Forgotten Jesus podcast onboarding report (PRI10 metadata-only preparation)

Date: 2027-01-01
Worktree: `/Users/johnwalker/Documents/github/plaisio-forgotten-jesus`
Branch: `feature/forgotten-jesus-onboarding` (created from `origin/preview` at
`ed1fdfce`, which includes merged PR #143 and PR #144)
Scope: metadata-only onboarding preparation for The Forgotten Jesus Podcast.
This checkpoint does **not** acquire a real transcript, ingest real transcript
text, process real podcast material with AI, publish research, change CKL or
Lexicon data, change public podcast research, alter Naked Bible artifacts, or
merge/promote any branch. Real acquisition, processing, quotation, and
publication remain blocked until the rights decisions below are recorded.

Revision note (2027-01-01): the recommended pilot is revised to follow the
podcast chronologically, beginning with Season 1. The pilot is now **S1E1,
S1E2, and S1E3**; the earlier S2E12/S3E4/S3E7 recommendation is replaced.
Season 1 Episode 1–3 identities were re-checked against official RSS,
official Season 1 show-notes metadata, and Tapesearch catalogue metadata.
The private workspace worker `batch_size` is set to `1` for the initial pilot
(one episode per initial worker assignment) with the 45-minute session budget
retained. No transcript was acquired, imported, normalized, or processed in
this revision.

## 1. Worktree and environment setup

- `git fetch origin --prune` verified `HEAD == origin/preview == ed1fdfce`.
- Existing worktrees and branches were preserved. New isolated worktree:
  `../plaisio-forgotten-jesus` with branch `feature/forgotten-jesus-onboarding`.
- Isolated Python virtual environment created with Python 3.13.15:
  `.venv/` inside the new worktree.
- Dependencies installed with the repository convention:
  `python -m pip install -e ".[dev,gui]"`.
- Dedicated persistent private state root (Git-ignored and excluded from
  deployments by `.vercelignore`/`.dockerignore`/`vercel.json`):
  `.bhf-data/forgotten-jesus-research/`.
- Private runtime layout created on first start: `console/` (private draft
  registry, local session tokens, session secret, explicit worker settings),
  `workspace/` (metadata-only episode catalogue), `queue.sqlite`,
  `review.sqlite`, `console.sqlite`, `backups/`, and runtime `imports/`,
  `cache/`, `checkpoints/`, `prompts/`, `inbox/`, `publication/`, `logs/`
  directories as those stages are used.
- Research Studio (`tools.research_console.server`) started against the
  private state root and returned HTTP 200 on `/healthz` and on the
  authenticated pages `/`, `/podcasts`, `/research`, `/review`, `/publish`,
  `/settings`, `/episodes`, and `/registry`.
- No synthetic demo fixtures were used for the real workspace; the workspace is
  not demo-marked (`is_demo_workspace == false`).

## 2. Forgotten Jesus source discovery and inventory

Observed on 2027-01-01 from the official public sources only. No official
source was assumed current without fetching it.

### Verified source metadata

| Field | Observed value | Notes / status |
|---|---|---|
| Proposed source ID | `forgotten_jesus` (requested) | Existing registry schema rejects underscores (`source_id` allows lowercase letters, digits, hyphens only). The private draft uses the compatible slug `forgotten-jesus`. Owner decision if the literal `forgotten_jesus` ID is required. |
| Podcast name | The Forgotten Jesus Podcast | Observed in RSS channel title, show page, and catalogue. |
| Publisher / copyright | Long Hollow Church | RSS `<copyright>` is `Long Hollow Church 2027`; RSS owner is `Long Hollow Church`. Exact legal name and required copyright wording still need owner confirmation. |
| Hosts | Robby Gallaty, Kandi Gallaty, Adam French | RSS channel description names all three; official show page names Robby and Kandi Gallaty. Per-person roles are not stated; draft lists all three as hosts and flags role confirmation. |
| Official show page | `https://longhollow.com/podcast/the-forgotten-jesus-podcast/` | HTTP 200; canonical WordPress term link. |
| Alternative page | `https://pastorrobbygallaty.com/podcast` | HTTP 200; generic pastor site page. Not used as episode identity source; show page is canonical for this checkpoint. |
| Official RSS feed | `https://rock.longhollow.com/GetChannelFeed.ashx?ChannelId=107&TemplateId=1714&Count=300` | HTTP 200, `application/rss+xml`, 245,071 bytes, 182 items. The WordPress site feed `.../podcast/the-forgotten-jesus-podcast/feed/` is a WordPress post feed (season resources), not the podcast episode feed. |
| Official subtitle / summary | "How Western Christians should follow an Eastern Rabbi." / podcast description naming Robby, Kandi, Adam and Hebraic culture | Observed in RSS channel metadata. |
| Language | `en` | Observed in RSS. |
| Episode media host(s) | `videopodcasts.s3.us-east-005.dream.io`, `videopodcasts.objects-us-east-1.dream.io`, `forgottenjesus.s3.us-east-005.dream.io` | Three feed-declared audio enclosure hosts observed across items. Added to the private draft `official_hosts` for metadata-only validation only; owner must confirm this host allowlist before acquisition. |
| Official transcript | Not confirmed | No verbatim official transcript link was found on the inspected official pages. Show notes and discussion guides are PDF resources, not treated as transcripts. |

### RSS episode inventory

- Total RSS items: **182**.
- Season counts (from `itunes:season` / `itunes:episode`):

| Season | Episodes | Episode numbers observed |
|---:|---:|---|
| 1 | 9 | 1–9 |
| 2 | 16 | 1–16 |
| 3 | 34 | 1–34 |
| 4 | 23 | 1–23 |
| 5 | 13 | 1–13 |
| 6 | 21 | 1–21 |
| 7 | 47 | 1–47 |
| 8 | 19 | 1–19 |
| **Total** | **182** | 8 seasons |

- Publication date range: 2023-01-03 (`S1E1 Why We Need To Think Like Jesus`)
  to 2026-12-22 (`S8E19 - Can You Be Too Comfortable to Need Jesus?`).
- All 182 items have a unique non-empty `guid` (the enclosure audio URL), a
  non-empty title, a parseable `pubDate`, `itunes:duration`, `itunes:season`,
  and `itunes:episode`. No duplicate GUIDs, duplicate titles, duplicate
  season/episode pairs, or gaps in episode numbering were found within RSS.
- 130 of 182 titles contain an explicit Scripture reference pattern (for
  example `- Matthew 6:10`, `(Genesis 22:1-14)`, `(Matthew 1:1-17)`).
- Episode descriptions are missing for 2 items: `Does Jesus Know You?` (S8E5)
  and `S3E26 The Magnificence Of The Magnificat Of Mary - (Luke 1:46-56)`.
- Item author (`itunes:author`) is empty for 2 items: `S7E31 Selfless Kingdom
  Living - Matthew 5:38-42` and `S5E2 The Three Temptations Everyone Faces
  And How To Overcome Them - (Matthew 4:1-11)`. The other 180 items list
  `Robby Gallaty`; the channel `itunes:author` is `Long Hollow Church`.
- Per-episode speaker attribution is not inferred. The draft stores the
  observed feed author in `contributors` and leaves episode `speakers` empty.

### Metadata conflicts and ambiguities (preserved, not invented)

1. **No per-episode official page URL.** Every RSS item `<link>` is the generic
   site root `https://longhollow.com`. No per-episode page was found on the
   official site (the WordPress `podcast` taxonomy has 13 resource/season
   entries, not per-episode pages). The existing validator requires a unique
   `episode_url` per episode. The draft therefore uses each feed-declared
   enclosure audio URL as the unique official episode reference and
   `media_url`. This policy and the three media-host allowlist entries require
   owner confirmation before any acquisition step.
2. **Show notes / discussion-guide numbering differs from RSS.** Official
   season show-note pages exist for seasons 1–7 and discussion-guide pages for
   seasons 3–8. Season 1 show notes list eleven PDF links: numbered S1E1–S1E10
   plus a `Bonus #1 Listener Questions & Answers` entry. Show-notes S1E1–S1E3
   match RSS; show-notes S1E4 is titled "When the Bible Seems to Contradict
   Itself" and has no matching RSS or Tapesearch episode observed; show-notes
   S1E5–S1E10 match RSS S1E4–S1E9 with a +1 offset. RSS tags
   `BONUS - Listener Questions & Answers #1` as S2E16 even though it was
   published 2023-02-16 and the Season 1 show-notes page lists it as Bonus #1.
   Season 6 guides include `Easter Bonus #1` and `Easter Bonus #2` between
   numbered episodes, while RSS carries them as S6E20 and S6E21. The season 8
   discussion-guide page lists 17 PDF resources, while RSS has 19 episodes
   (latest items S8E18 and S8E19 are absent from the observed guide list).
   Show-note and discussion-guide PDFs were not downloaded and are not treated
   as transcripts.
3. **Tapesearch inventory differs from RSS (183 vs 182).** See section 3.
4. **Missing descriptions/authors.** Two items lack descriptions and two items
   lack item authors, as listed above; these facts remain unknown/empty rather
   than being filled from inference.
5. **Episode host roles are not stated in RSS.** The official show page and
   feed use "The Forgotten Jesus Podcast". Host roles must not be inferred for
   every episode from the channel description.

### Private draft registry entry

Prepared only in the private Research Console draft workspace:

- Private draft registry: `.bhf-data/forgotten-jesus-research/console/registry.json`
  (tracked `framework/research/podcasts/sources.json` was not modified).
- Private metadata catalogue: `.bhf-data/forgotten-jesus-research/workspace/forgotten-jesus-episodes.json`
  (182 episode records; referenced from `episode_catalogue_path`).
- Validation (`source validate --json`): **valid**, 0 errors, 2 sources,
  661 episodes (479 read-only Naked Bible + 182 Forgotten Jesus).
- Registry fields: metadata-only, `metadata_verification_status:
  "partially_verified"`, `verified_at: "2027-01-01"`, verification sources
  [official RSS feed, official show page], `transcript.availability:
  "not_linked"`, `transcript.official_url: null`, `authorized_source_reference:
  null`, all four rights decisions `unknown` with null evidence/date/decision
  maker, locator types `["timestamp", "chunk", "paragraph"]`, quotation limit
  `0`, publication channels `["draft_only"]`, no public artifact path.
- Revision: 1. Fingerprints recomputed from the private catalogue and podcast
  metadata.

## 3. Tapesearch third-party transcript provider evaluation

Catalogue inspected (public pages): `https://www.tapesearch.com/podcast/the-forgotten-jesus-podcast/1662689332`
and `?page=4`. Documentation inspected: `/about`, `/api/access`, `/api/tos`,
`/tos`, and `api.tapesearch.com/v1/public/docs` (HTTP 200). No Tapesearch
transcript was downloaded, no account or API key was created, and no automated
acquisition or bulk download was attempted. Direct `curl` requests to
Tapesearch pages returned HTTP 403; public pages were read through normal
browsing only.

### Inventory and transcript coverage

- Tapesearch catalogue reports **183 episodes**, four listing pages. The
  inspected pages show entries from the newest season 8 down to early season 1
  and display a "Transcribed - Published: <date>" label.
- **Coverage count is 183/183 catalogue entries in the provider's own pages,
  but full transcript completeness is not independently verified**: the
  episode page shows only a preview when logged out ("Please login to see the
  full transcript"), and no transcript was downloaded.
- One extra catalogue entry titled `test` is not in the official RSS feed. Its
  description references the podcast discussion guide/show-notes links. It is
  likely an unlisted/test upload, but its status is **unknown** and it must not
  be onboarded as a canonical episode without publisher confirmation.
- Episode ordering/labels differ from RSS in places: the `BONUS - Listener
  Questions & Answers #1` entry appears without the `S2E16` prefix among early
  season 1 entries; some titles differ in punctuation/wording or omit the
  season/episode prefix (for example Tapesearch lists `Does Jesus Know You?`
  without the `S8E5` prefix, and lists `Did the Church Change Baptism?` without
  a season/episode prefix). The public season discussion guide uses
  `Do You Know Jesus` while RSS uses `Does Jesus Know You?`.
- Matching strategy required: match by normalized title + publication date +
  season/episode number, and use the provider episode UID (for example
  `NbUfpfZg5cGj3ww9D8Txpk`) only as third-party provenance. The provider page
  does not expose the RSS GUID; matching must fail closed and be reviewed by an
  operator rather than guessed.

### Formats and capabilities

| Capability | Observation | Decision |
|---|---|---|
| TXT | Documented by the provider FAQ as plain text without timestamps. | Usable only when timestamp locators are not required; timestamp locators are preferred, so do not prefer TXT where VTT/SRT is authorized. |
| VTT | Documented; timestamps included. | Preferred format when authorized. The pipeline normalizer already preserves VTT timestamps; parser coverage was hardened in this checkpoint. |
| SRT | Documented; timestamps included. | Preferred format when authorized. SRT comma-millisecond cue parsing was fixed in this checkpoint. |
| Timestamped JSON | API example returns `transcript` entries with `timestamp`, `text`, `location`. | Not implemented as a normalizer input. JSON from the API is blocked by API terms until written permission exists; future reuse would add a generic JSON normalizer. |
| API availability | Documented public API with API key; example endpoints `/v1/public/count` and `/v1/public/episode?uid=...`; 2000 requests/day limit on the API plan; public API access plan listed at $60/month. | Not used. Requires API terms exemption and publisher rights. |
| Operator-assisted local import | Full episode transcript and downloads are gated by login; the public page shows a preview only. | Pipeline did not previously support operator-supplied local transcript files. A generic authorized local-import capability was added (section 4). Do not automate or bulk-download. |
| Bulk download | "Bulk download" is shown on the catalogue page. | Bulk automated acquisition is prohibited by provider terms without written permission; not used. |

### Transcript quality, timestamps, speakers, duplicates, revisions

- **Accuracy/completeness:** Tapesearch states transcripts are AI-generated,
  not verified with creators, and may be incomplete or inaccurate. The FAQ
  notes possible timestamp drift of a few seconds when advertisements differ
  from the transcription-time audio. Treat the provider transcript as a
  third-party approximation, not a publisher-verified transcript.
- **Speaker attribution:** The visible transcript text has timestamp markers
  only; no speaker labels or diarization are shown. Do not assume AI-generated
  speaker attribution is correct. Speaker attribution must remain unknown
  unless confirmed independently or by the publisher.
- **Timestamps:** Visible timestamps are monotonic (`0:00.0`, `0:16.2`, …).
  Our normalizer validates timestamp ordering and locator ranges against
  episode duration; invalid or out-of-range timestamps fail closed. Timestamp
  accuracy against audio is not verified in this checkpoint.
- **Duplicate detection:** The pipeline's transcript checksum and normalized
  text fingerprints detect duplicate transcript bytes. The Tapesearch `test`
  entry and title variants are metadata-level duplicate/conflict signals; they
  require human resolution before ingestion.
- **Revision tracking:** No documented Tapesearch revision or ETag identifiers
  were observed in the public documentation/pages. The local import records
  checksum, import timestamp, provider, provider reference, and creates a new
  acquisition revision with retained old blobs when bytes change; unchanged
  bytes are idempotent with zero writes.
- **Provider attribution:** Local imports record `provider` and
  `provider_reference` in the cache manifest and acquisition checkpoint. The
  Tapesearch episode page states generated transcripts are the property of
  Long Hollow Church and are distributed under Fair Use; Tapesearch
  transcripts are not guaranteed accurate. This is a provider claim, not a
  PLAISIO legal determination.

### Provider terms reviewed (summary)

- **API Terms & Conditions** (`https://www.tapesearch.com/api/tos`): no
  competing application, no resale, no scraping/crawling/systematic harvesting;
  **applications must not store the data server-side; limited-time caching is
  admissible; temporary storage for analysis/inference is allowed**; accuracy
  not guaranteed; transcripts probably incomplete/incorrect and not verified
  with creators; revocable non-exclusive license; revocation requires ceasing
  use and deleting data; contact support for exemptions.
- **Website Terms of Service** (`https://www.tapesearch.com/tos`): automated
  tools/scripts/bots to scrape, extract, or access data beyond reasonable usage
  are prohibited; excessive downloading/automated data extraction may lead to
  suspension/termination.
- **Consequence:** persistent local caching of API-fetched transcripts and
  derived publication require a written Tapesearch exemption/permission, in
  addition to the publisher's four rights decisions. Public availability, a
  subscription, or attribution is not publication permission.

## 4. Adapter and normalization readiness audit

Audited existing code before changing anything. Reused existing components;
no new ingestion framework, console, or taxonomy was created.

| Capability | Existing support before this checkpoint | Action |
|---|---|---|
| Official RSS metadata | `GenericRssHtmlAdapter` reads RSS/Atom feeds and official HTML archives with safe XML and host validation. It did not read `itunes:season` / `itunes:episode`, and its candidate merge collapsed two items sharing one generic link even when GUIDs differed. | Fixed generically: RSS parser now reads standard `itunes:season` / `itunes:episode`; merge only collapses by URL when GUIDs are not both present and distinct. Verified with a synthetic shared-link feed. |
| Local TXT / bracketed timestamps | Supported (`text/plain`, `[HH:MM:SS] text`, form-feed pages). | Reused unchanged. |
| WebVTT | Content type accepted; timed cue parsing existed but did not skip WebVTT `NOTE`/`STYLE` blocks or arbitrary cue identifiers cleanly. | Hardened generic cue-block parser: skips headers, note/style/region blocks, cue identifiers and numbered indexes; accepts cue settings. Timestamps preserved. |
| SRT | Content type accepted, but cue timestamps with comma milliseconds (`HH:MM:SS,mmm -->`) did not match the cue regex, and numbered cue indexes after the first cue could become transcript text. | Fixed generic cue parser: accepts comma or period milliseconds, skips SRT cue indexes and separators, preserves start/end timestamps and multi-line cue text joining. |
| Timestamped JSON | Not supported. | Not implemented; not required while no API authorization exists. Recorded as a future generic adapter only if API access is authorized. |
| Official RSS metadata verification | `verify_metadata` checks official episode HTML; Forgotten Jesus has no per-episode page. | Draft registry marks episode metadata `partially_verified` against RSS/show page only; per-episode verification remains a limitation. |
| Authorized operator-assisted local transcript import | Not supported. Acquisition only fetched official transcript URLs from official hosts. | Added generic `run_local_import` and CLI `import-local` (reusable for any future podcast/provider). |

### Added local-import capability (generic, reusable)

Files changed (tracked): `framework/research/podcasts/adapters.py`,
`framework/research/podcasts/transcript.py`,
`framework/research/podcasts/pipeline.py`,
`framework/research/podcasts/__init__.py`, `tools/podcast_research.py`,
`tests/test_podcast_research_pri10c_forgotten_jesus.py`, plus documentation.

Behavior preserved and added:

- **Rights gating:** acquisition rights must be `granted`; missing/unknown
  rights write only a blocked acquisition checkpoint and no transcript cache
  blob. Processing rights remain enforced by the existing normalization stage,
  so an authorized import cannot bypass missing processing permission.
- **Authorized local files only:** the input file must resolve inside the
  private state root under `imports/<source_id>/`; symlinks, traversal outside
  that directory, missing files, unsupported extensions, oversized files, and
  empty files fail closed. Supported types: `.txt` (`text/plain`), `.html`/
  `.htm`, `.vtt` (`text/vtt`), `.srt` (`application/x-subrip`), `.pdf`.
- **Cache and provenance:** bytes are stored in the existing checksum-addressed
  ignored cache; cache manifest entries record `acquisition_method:
  "operator_local_import"`, a `local_import` object (file name, private import
  relative path, checksum, imported time, content type, provider,
  provider reference, operator-supplied flag), and `retrieval_provenance`
  (`method`, `provider`, `provider_reference`, `network_request: false`).
  `origin_url` remains the official episode/transcript reference; provider
  references remain provenance only and are not added to `official_hosts`.
- **Checkpoint compatibility:** the import writes the existing acquisition
  checkpoint contract consumed unchanged by `run_normalization`, so
  normalization, chunking, prompts, review, rights, and publication gates are
  reused without changes.
- **Idempotency and revision history:** unchanged file bytes + same provider
  metadata + same official reference return `unchanged` with zero writes.
  Changed bytes create a new acquisition revision, keep all earlier
  checkpoints and cache blobs, and normalization creates a new normalized
  document revision.
- **Deterministic normalization:** SRT/VTT cue parsing is deterministic;
  repeated normalization of identical bytes produces identical output.
  Timestamp locators survive; cue markup is not emitted as transcript text.
- **Security/authorization unchanged:** no host allowlist weakening, no
  automatic bulk download, no provider scraping, no new credentials or
  deployment paths. Private imports/cache stay under the ignored state root.
- **Tests:** `tests/test_podcast_research_pri10c_forgotten_jesus.py` (6 tests)
  covers iTunes RSS season/episode parsing with shared links and distinct GUIDs,
  SRT/VTT timestamp normalization and idempotency, rights-blocked dry-run/live
  imports with zero transcript writes, path/symlink/unsupported-file rejection,
  provenance/idempotency/revision history/normalization handoff, and
  processing-rights enforcement.

Remaining adapter gap: timestamped JSON input is not normalized. It is not
required until Tapesearch API use is authorized in writing; if authorized,
implement it generically as a JSON normalizer and keep API terms/rights gates.

## 5. Research Studio preparation and guided workflow verification

- Private workspace initialized at `.bhf-data/forgotten-jesus-research/`.
- Private draft registry entry for `forgotten-jesus` prepared as metadata-only
  and validated (0 errors).
- Research Studio started against the private workspace; authenticated pages
  verified:
  - **Dashboard** (`/`): 200.
  - **Podcasts** (`/podcasts`): 200; shows 2 sources, 661 episodes, 0
    selectable; Forgotten Jesus card shows Long Hollow Church, 182 episodes,
    "Transcripts available 0 accessible", all four rights `unknown`,
    "Publication stays blocked until a human reviewer records a granted
    publication rights decision", season groups Season 1–8, per-episode
    `transcript: not_linked`, `normalization: not recorded`, `research: not
    started`, and the blocked next action: "No normalized selectable episodes
    are available for this source right now. Complete normalization in the
    private pipeline first."
  - **Research** (`/research`): 200; guided
    `Select Episodes → Prepare Research → Run Freebuff → Import Results → Review Observations`
    flow available; no research job exists yet; selecting episodes is blocked
    until normalized episodes exist.
  - **Review** (`/review`): 200; 0 pending observations.
  - **Publish** (`/publish`): 200; readiness checklist shows missing
    acquisition, processing, quotation, and publication rights and blocks
    publication; Git publication is separate.
  - **Settings** (`/settings`, `/settings/smoke`): 200; advanced tools
    available; workspace is correctly identified as a real private workspace,
    so guided synthetic smoke preparation is refused there as designed.
  - Advanced `/episodes` and `/registry` pages: 200; private draft registry
    shows source valid, 182 configured episodes, 0 metadata-verified (per the
    Registry page's own counter semantics), 0 accessible transcripts, all
    rights `unknown`, `publication: draft_only`.
- Existing PRI10B simplified six-section interface preserved; no new console,
  dashboard, or application was added; no UI code changed.
- Status distinctions available in the interface: discovered episodes (listed
  from registry/catalogue), transcript availability (`not_linked` /
  `linked_unchecked` / `accessible` / `failed` / `restricted` and "Transcripts
  available" counts), acquisition/normalization state ("not recorded" /
  complete), selectable normalized episodes (ready for extraction), research
  job/episode state (not started / in progress / complete), editorial review
  counts (pending/awaiting review), rights/publication readiness (publication
  eligible only after gates pass).

## 6. Freebuff worker preparation

Reused the existing `freebuff-interactive` worker integration; no Freebuff CLI
flags were invented and no automatic session chaining was added. Verified in
code and tests:

- **Session budget:** private workspace settings saved explicitly for the
  initial chronological pilot: `batch_size: 1` (one episode per initial worker
  assignment; set from the default 5 on 2027-01-01),
  `session_budget_minutes: 45` (allowed range 45–50), `max_attempts: 3`,
  `default_adapter: "freebuff-interactive"`,
  `default_template_id: "research-extraction-pri5"`.
- **Persistent checkpoints:** queue/job/episode/lease state in private
  `queue.sqlite`, prompts and checkpoints in private state, metadata-only
  worker log in `logs/worker-sessions.jsonl`.
- **Partial completion and continuation prompts:** prompt template assigns
  unfinished episodes/chunks only, requires an internal cutoff, chunk coverage
  recording, partial proposals for assigned chunks, and continuation after
  interruption preserves completed episodes/checkpoints and attempt accounting.
- **Atomic proposal inbox:** prompts require one complete JSON proposal per
  episode written via same-directory temp file, flush/fsync, rename; controller
  ingests inbox files explicitly and idempotently.
- **Duplicate prevention and explicit import:** proposal IDs/checksums and
  explicit validated ingestion prevent duplicates; re-ingestion reports
  duplicates; accepted observations stay draft, pending, and
  publication-ineligible.
- **Recovery:** expired leases/interrupted sessions/usage limits show
  plain-language state and explicit recover/continue actions; provider limits
  are never bypassed; the console never executes Freebuff or proves an
  external process is running.
- Documented Freebuff CLI flags remain only `--continue`, `--cwd`,
  `--trust-agents`, `--version`, `--help`; no headless/structured-output/
  timeout/auto-chain assumptions.
- No real Freebuff session was started and no real transcript material was
  used.

## 7. Research extraction template and taxonomy verification

Reused `research-extraction-pri5` (template `research_extraction_v2.txt`) and
the existing canonical subject taxonomy from
`bhf_web/services/research_subjects.py` (7 subject IDs) and allowed evidence
classifications (8 values). No duplicate subjects were created; CKL taxonomy
was not changed.

| Requested extraction domain | Existing template field/rule or canonical subject |
|---|---|
| Historical and cultural context | `historical_cultural_context` field; evidence classification `historical_context`; prompt category "Cultural practices and theological interpretations". |
| Ancient Near Eastern context | Prompt category "Historical and ancient Near Eastern context"; `archaeology_ancient_history` / `people_events_relationships`. |
| Second Temple Judaism | Prompt category "Second Temple and Greco-Roman context"; `historical_context` / `archaeology_ancient_history`. |
| Biblical narrative connections | Prompt category "Literary structures and biblical narrative connections"; subject `biblical_narrative`. |
| Hebrew and Greek terminology | Prompt category "Hebrew, Aramaic, and Greek observations"; `original_language_observations` (allowed languages `hebrew`, `aramaic`, `greek`, `other`); subject `language_text`; classification `language_observation`. |
| Divine Council and cosmic geography | Prompt category "Divine Council and cosmic geography"; subject `divine_council_cosmic_geography`. |
| Archaeology | Prompt category "Archaeological and geographical references"; subject `archaeology_ancient_history`; `historical_context`. |
| Biblical geography | Subject `biblical_geography`. |
| Messianic themes | `themes_biblical_connections` subject; classifications `theological_interpretation` / `secondary_source_interpretation`; interpreted from supported source material only. |
| Covenants | `themes_biblical_connections` and `people_events_relationships`; `theological_interpretation`; no separate prompt bullet or subject was added. |
| Rabbinic traditions | Historical/cultural context field and `themes_biblical_connections` / `archaeology_ancient_history` with `secondary_source_interpretation` or `historical_context`; no separate prompt bullet or subject was added. |
| Literary structure | Prompt category and `biblical_narrative`; classification `literary_observation`. |
| Explicit and inferred Scripture relationships | Enforced by template rules and validators: explicit relationships use `explicit` with `primary_passage`, `explicit_cross_reference`, or `supporting_scripture`; inferred relationships use `inferred` with `literary_theological_connection`, `comparative_context`, or `interpretive_association`; canonical Scripture references only. |
| Competing interpretations | `competing_interpretations` field and prompt category; included in classification report. |
| Cross-Testament connections | Supported through explicit/inferred Scripture relationship fields and `themes_biblical_connections` / `biblical_narrative`. |

The template explicitly instructs not to force a category where the source does
not support it, allows no-observation proposals with `non_research_reason`,
preserves speaker attribution, timestamp locators, AI disclosure, grounding
status, and uncertainty, and validates locators against normalized documents.
No template or taxonomy change was made in this checkpoint, so existing
template hashes and subject validation remain stable.

## 8. Revised chronological pilot plan and verified Season 1 inventory

The previously recommended S2E12/S3E4/S3E7 pilot is replaced. The pilot now
follows the podcast chronologically and begins with **Season 1, Episode 1;
Season 1, Episode 2; and Season 1, Episode 3**. Season 1 establishes the
foundational concepts that later seasons build on, so later episodes will
preserve relationships to these foundations instead of treating each episode as
isolated research.

Only public metadata was observed on 2027-01-01. No transcript content was read
or acquired.

### Verified identity rules

- RSS item `guid` is the identity source. Episode IDs use the existing
  deterministic policy (`forgotten-jesus:ep-` plus a 12-hex digest of the GUID).
  All 182 catalogue IDs match `derive_episode_id(...)` for their GUID.
- RSS `itunes:season` and `itunes:episode` are the numbering authority for the
  draft catalogue. Official show-notes numbering and Tapesearch labels are
  reconciliation evidence only. They are not substituted for RSS identity.
- Tapesearch episode UIDs are recorded as third-party provenance only (section
  3). They are not official identity and do not change the official host
  allowlist.
- Per-episode speaker attribution remains unconfirmed: the RSS item author is
  `Robby Gallaty` for all Season 1 items, episode `speakers` remains empty, and
  the channel hosts are not inferred as the speaker of every segment.
- Official show notes and discussion-guide PDFs are resource documents, not
  transcripts. They were not downloaded.

### Season 1 inventory (RSS primary identity; observed 2027-01-01)

Season 1 contains **9 numbered RSS episodes** (S1E1–S1E9). All titles, dates,
durations, and GUIDs below were observed in the official RSS feed and match the
private catalogue `.bhf-data/forgotten-jesus-research/workspace/forgotten-jesus-episodes.json`.

| RSS | RSS title | Published | Duration | Episode ID | RSS GUID |
|---|---|---|---|---|---|
| S1E1 | Why We Need To Think Like Jesus | 2023-01-03 | 25:04 | `forgotten-jesus:ep-6b4369ea4b31` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E1_Final.mp3` |
| S1E2 | Eastern Thinking vs. our Western Perspective | 2023-01-09 | 24:51 | `forgotten-jesus:ep-63f48390ea82` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E2_FINAL.mp3` |
| S1E3 | How To Think Like Jesus | 2023-01-16 | 34:15 | `forgotten-jesus:ep-ae05a8351ac9` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E3_FINAL.mp3` |
| S1E4 | The Order of the Hebrew Bible vs. the Present Bible we have. | 2023-01-30 | 27:51 | `forgotten-jesus:ep-c1f36eef9a6d` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E4_Final.mp3` |
| S1E5 | What is the Tanak? | 2023-02-06 | 31:08 | `forgotten-jesus:ep-4a470d49fb29` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E5_Final.mp3` |
| S1E6 | What’s the big deal about Moses? | 2023-02-13 | 28:11 | `forgotten-jesus:ep-fa1fcd6c105b` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E6_Final.mp3` |
| S1E7 | This Is My Beloved Son | 2023-02-20 | 22:52 | `forgotten-jesus:ep-14374c3cbcc7` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E7_Final.mp3` |
| S1E8 | Mystery and Paradox | 2023-02-27 | 24:08 | `forgotten-jesus:ep-e57aae6898b5` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E8_Final.mp3` |
| S1E9 | The Difference In “We” vs. “Me” | 2023-03-06 | 31:50 | `forgotten-jesus:ep-8d914fe11bca` | `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S1E9_Final.mp3` |

### Initial pilot selection (S1E1–S1E3)

| Order | RSS identity | Episode ID | Tapesearch UID (provenance only) | Basis for selection (RSS metadata only) |
|---|---|---|---|---|
| 1 | S1E1 Why We Need To Think Like Jesus (2023-01-03, 25:04) | `forgotten-jesus:ep-6b4369ea4b31` | `4TsHzzqSDkGNvuZo55yn4z` | RSS description says the episode begins the journey of understanding the Jewishness of Jesus; establishes the series foundation. |
| 2 | S1E2 Eastern Thinking vs. our Western Perspective (2023-01-09, 24:51) | `forgotten-jesus:ep-63f48390ea82` | `fRkEQDS2tPzGJJkcW29vWa` | RSS description says Pastor Robby shares how he came to view Scripture with an eastern, Hebraic mindset; introduces interpretive perspective. |
| 3 | S1E3 How To Think Like Jesus (2023-01-16, 34:15) | `forgotten-jesus:ep-ae05a8351ac9` | `NntUcnqiJ9RmstXVK8iLF6` | RSS description contrasts 21st-century western reading with the original context and an eastern worldview lens; builds directly on S1E1–S1E2. |

All three RSS identities align with the official Season 1 show-notes entries and the Tapesearch catalogue. S1E3 is longer (34:15) and may require continuation after an internal cutoff; partial chunk coverage and continuation prompts are preserved.

### Provider numbering reconciliation and discrepancies

Observed sources: official RSS feed
`https://rock.longhollow.com/GetChannelFeed.ashx?ChannelId=107&TemplateId=1714&Count=300`,
official Season 1 show-notes page
`https://longhollow.com/podcasts/the-forgotten-jesus-podcast/show-notes/the-forgotten-jesus-season-one/`,
and Tapesearch pages
`https://www.tapesearch.com/podcast/the-forgotten-jesus-podcast/1662689332?page=5`
(public catalogue read only; no transcript downloaded).

| RSS identity | Official Season 1 show-notes entry | Tapesearch entry | Reconciliation decision |
|---|---|---|---|
| S1E1 | S1 E1 Why We Need to Think Like Jesus | S1E1 Why We Need To Think Like Jesus (3 Jan 2023) | Aligned. RSS identity used. |
| S1E2 | S1 E2 Eastern Thinking vs. our Western Perspective | S1E2 Eastern Thinking vs. our Western Perspective (9 Jan 2023) | Aligned. RSS identity used. |
| S1E3 | S1 E3 How To Think Like Jesus | S1E3 How To Think Like Jesus (16 Jan 2023) | Aligned. RSS identity used. |
| S1E4 | S1E5 The Order of the Hebrew Bible vs. the Present Bible we have | S1E4 same title (30 Jan 2023) | Show notes are offset +1 from RSS starting here. RSS and Tapesearch align; RSS numbering used. |
| S1E5 | S1E6 What is the Tanak? | S1E5 What is the Tanak? (6 Feb 2023) | Show notes offset +1. RSS and Tapesearch align; RSS numbering used. |
| S1E6 | S1E7 What’s the big deal about Moses? | S1E6 same title (13 Feb 2023) | Show notes offset +1. RSS and Tapesearch align; RSS numbering used. |
| S1E7 | S1E8 This Is My Beloved Son | S1E7 same title (20 Feb 2023) | Show notes offset +1. RSS and Tapesearch align; RSS numbering used. |
| S1E8 | S1E9 Mystery and Paradox | S1E8 same title (27 Feb 2023) | Show notes offset +1. RSS and Tapesearch align; RSS numbering used. |
| S1E9 | S1E10 The Difference In “We” vs. “Me” | S1E9 same title (6 Mar 2023) | Show notes offset +1. RSS and Tapesearch align; RSS numbering used. |
| Not numbered in RSS Season 1 | S1E4 When the Bible Seems to Contradict Itself (PDF link only observed) | Not observed in Tapesearch | **Unresolved:** no RSS item with this title was observed. Do not create or onboard this as a canonical episode without publisher confirmation. |
| RSS tags this item S2E16 | `Bonus #1 Listener Questions & Answers` (show-notes page lists it between S1E7 and S1E8) | `BONUS - Listener Questions & Answers #1` listed among Season 1-era entries without an S-prefix (16 Feb 2023) | **Unresolved container mismatch:** RSS tags it Season 2 Episode 16 (`forgotten-jesus:ep-262b38db0ccf`, 01:03:13, GUID `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_BONUS_Ep2.mp3`). Keep the RSS tag unchanged; the owner must decide whether it belongs in the Season 1 backlog before any expansion. |

- Tapesearch lists **183 episodes** vs **182** RSS items; the extra `test` entry remains excluded and must not be onboarded without publisher confirmation.
- Tapesearch titles, season labels, and publication dates for S1E1–S1E9 match RSS; Tapesearch provider UIDs (S1E4 `9eXpL8ZDtWEQrzGA37o5Me`, S1E5 `YDNyiAX2rmNqsRFR63ri49`, S1E6 `7nxE22AxoxttZFQTV9D37E`, S1E7 `3aDuyXZBn9gaK5sXQY8Nei`, S1E8 `jZAogP5AT23fhtuS6KJNf8`, S1E9 `73QLo5KtUzwhbvTC2vrtch`, Bonus `k4rGjY5kpqhV6tDYrYid5w`) are provenance only.
- Direct automated `curl` requests to Tapesearch returned HTTP 403; catalogue pages were read through normal browsing only, with no automated acquisition or bulk download.

### Extended pilot backlog (RSS Season 1 remainder)

After the first three episodes are accepted, the intended order is chronological through the remaining Season 1 episodes. These episodes are prepared in the metadata-only catalogue; they are not queued.

| Order | RSS identity | Published | Duration | Episode ID | Tapesearch UID (provenance only) |
|---|---|---|---|---|---|
| 4 | S1E4 The Order of the Hebrew Bible vs. the Present Bible we have. | 2023-01-30 | 27:51 | `forgotten-jesus:ep-c1f36eef9a6d` | `9eXpL8ZDtWEQrzGA37o5Me` |
| 5 | S1E5 What is the Tanak? | 2023-02-06 | 31:08 | `forgotten-jesus:ep-4a470d49fb29` | `YDNyiAX2rmNqsRFR63ri49` |
| 6 | S1E6 What’s the big deal about Moses? | 2023-02-13 | 28:11 | `forgotten-jesus:ep-fa1fcd6c105b` | `7nxE22AxoxttZFQTV9D37E` |
| 7 | S1E7 This Is My Beloved Son | 2023-02-20 | 22:52 | `forgotten-jesus:ep-14374c3cbcc7` | `3aDuyXZBn9gaK5sXQY8Nei` |
| 8 | S1E8 Mystery and Paradox | 2023-02-27 | 24:08 | `forgotten-jesus:ep-e57aae6898b5` | `jZAogP5AT23fhtuS6KJNf8` |
| 9 | S1E9 The Difference In “We” vs. “Me” | 2023-03-06 | 31:50 | `forgotten-jesus:ep-8d914fe11bca` | `73QLo5KtUzwhbvTC2vrtch` |

Conditional backlog candidate (not in numbered Season 1 order until the owner resolves the discrepancy): `BONUS - Listener Questions & Answers #1` (`forgotten-jesus:ep-262b38db0ccf`, 2023-02-16, 01:03:13, RSS S2E16; show notes Season 1 Bonus #1; Tapesearch no-prefix Season 1-era listing). Do not substitute it for any numbered episode.

### Pilot plan and rights gates

1. Metadata-only entry is prepared for all 182 episodes. The initial pilot uses S1E1–S1E3 above; the extended backlog is S1E4–S1E9 in order.
2. Do not acquire or import transcripts for the pilot until:
   - acquisition, processing, quotation, and publication rights are recorded separately with evidence references and dates; and
   - if Tapesearch is the source, written Tapesearch terms exemption/permission is recorded for persistent storage/derived use; and
   - the owner confirms the feed media-host allowlist and the unique episode-reference policy; and
   - the owner resolves the Season 1 show-notes S1E4 and Bonus #1 reconciliation questions (section 14).
3. After authorization, the operator imports each authorized transcript file locally with `import-local` (dry-run first), normalizes it, and selects only normalized episodes in Research Studio.
4. Workflow verification until then uses synthetic fixtures: existing PRI10C, PRI5, and PRI10B tests verify prompt generation, atomic proposal inbox, explicit ingestion, editorial review, and publication gates without real material. No real transcript acquisition or extraction was run.
5. Quotation remains zero words; publication remains blocked; derived observations stay draft/pending/publication-ineligible until human review and publication gates pass.

## 9. Foundational research priorities (Season 1)

These are extraction priorities, not assumed conclusions. Only create observations supported by the actual assigned source material. A chunk with no supported research claim may produce no observation and uses `non_research_reason` when the whole proposal is empty. Do not force every priority into every episode or chunk.

The existing `research-extraction-pri5` template (`research_extraction_v2.txt`), the 7 shared subject IDs, and the allowed evidence classifications cover these priorities without a template or taxonomy change. Table below maps each priority to existing fields/rules; no new subject was added.

| Season 1 foundational priority | Existing template category / field | Existing subject / classification mapping | Qualification and gap handling |
|---|---|---|---|
| Jewish identity and cultural context of Jesus | "Cultural practices and theological interpretations"; `historical_cultural_context`; `speaker_argument` | `archaeology_ancient_history` / `people_events_relationships`; `historical_context` or `secondary_source_interpretation` | Treat speaker claims as speaker interpretation unless independently verified; keep the speaker's argument and evidence boundary explicit. |
| Hebraic thought and worldview | `historical_cultural_context`; "Cultural practices and theological interpretations" | `themes_biblical_connections` / `people_events_relationships`; `historical_context`, `secondary_source_interpretation`, or `theological_interpretation` | No dedicated worldview subject or prompt bullet; use `research_domain` to label the theme and do not present it as established fact. |
| Eastern and Western interpretive perspectives | "Competing interpretations and interpretive qualifications"; `competing_interpretations`; `interpretive_qualifications` | `secondary_source_interpretation` / `theological_interpretation`; subject `themes_biblical_connections` or `biblical_narrative` | Describe each perspective with its position, advocate/tradition if stated, and speaker assessment; do not collapse complementary or competing views. |
| Ancient Near Eastern context | "Historical and ancient Near Eastern context"; `historical_cultural_context` | `archaeology_ancient_history`; `historical_context` | Keep evidence locator; do not add unsupported background. |
| Hebrew Scriptures and biblical canon | "Literary structures and biblical narrative connections"; `historical_cultural_context` | `biblical_narrative` / `themes_biblical_connections`; `historical_context` or `textual_observation` | No separate canon subject or prompt bullet; use `research_domain` and explicit Scripture relationships; do not change taxonomy. |
| Torah and covenant relationships | "Primary and related Scripture passages"; "Cultural practices and theological interpretations" | `themes_biblical_connections` / `biblical_narrative`; `theological_interpretation` or `textual_observation` | No dedicated covenant subject; use existing fields and explicit/inferred relationship rules. |
| Literary patterns and biblical symbolism | "Literary structures and biblical narrative connections" | `biblical_narrative`; `literary_observation` | Mark inferred symbolism as inferred, not as an explicit speaker claim. |
| Historical and cultural interpretation | "Cultural practices and theological interpretations"; `historical_cultural_context` | `archaeology_ancient_history` / `people_events_relationships`; `historical_context` or `secondary_source_interpretation` | Use `verified_evidence` only with named verification sources; otherwise keep unverified and use `evidence_boundary_note`. |
| Biblical narrative connections | "Literary structures and biblical narrative connections" | `biblical_narrative`; `literary_observation` | Use explicit or inferred `scripture_relationships`; never store an inferred association as explicit. |
| Old Testament and New Testament relationships | Scripture mapping rules and `scripture_relationships` | `themes_biblical_connections` / `biblical_narrative`; explicit or inferred relationship types | Explicit references require explicit types; inferred connections require inferred-only types; canonical references only. |
| First-century Judaism | "Second Temple and Greco-Roman context" | `archaeology_ancient_history` / `people_events_relationships`; `historical_context` | Preserve locator; distinguish historical evidence from speaker interpretation. |
| Interpretive methods discussed by the speakers | `speaker_argument`; `interpretive_qualifications`; `competing_interpretations` | `secondary_source_interpretation` / `theological_interpretation` | Record the method as what the speaker says; do not present the method as independently established. |
| Speaker interpretation vs established historical evidence and other scholarly perspectives | `evidence_classifications`; `speaker_argument`; `verified_evidence`; `evidence_boundary_note` | Distinct `secondary_source_interpretation` vs `historical_context` / `textual_observation` / `other`; `verified_evidence.verification_status` and sources | Never fabricate a citation or verification; `source_grounding_status` is automated and separate from human review; all outputs remain draft. |

## 10. Cross-episode relationship and trail strategy

The existing observation relationship fields and research trail candidate framework are reused without a schema, validator, CKL, or taxonomy change:

- **Individual attribution preserved.** Every observation keeps its `source_id`, `episode_id`, speaker, provenance, and locator IDs. Distinct observations are never merged merely because they discuss the same subject; duplicate and conflict detection reports only flag them for human review.
- **Explicit relationships.** A speaker's explicit Scripture reference uses `scripture_relationships` with `relationship_basis: "explicit"` and an explicit relationship type. An explicit reference to a previous episode or earlier teaching uses a `research_trail_relationships` candidate with `relationship_basis: "explicit"` and a `basis_locator_id` pointing to the current-episode locator. The worker does not invent an earlier observation ID: because initial assignments contain one episode and no prior observation IDs, `related_observation_id` stays null unless a verifiable ID is supplied.
- **Inferred relationships.** Thematic, typological, or comparative links use `relationship_basis: "inferred"` with inferred-only relation types; the summary states what is inferred and the basis locator identifies the passage or statement supporting the inference. Never store an inferred link as explicit.
- **Candidate research trails.** Workers may create `research_trail_relationships` candidate items with `candidate_id`, `title`, `relationship_summary`, `relationship_basis`, optional `related_observation_id`, optional `basis_locator_id`, and `status: "candidate"`. Candidates never create, edit, or publish trail records or CKL records automatically.
- **Connection types to look for (when supported by source material):** foundational concepts introduced in earlier episodes; later elaboration of earlier concepts; explicit references to earlier episodes; recurring Scripture passages; related historical and cultural observations; complementary or competing interpretations; cross-Testament relationships; candidate research trails.
- **Editorial review.** Candidate relationships are stored in the observation record and are visible in the review page's Full observation JSON. The review backend lists `research_trail_relationships_json` as an editable advanced field, but the standard review page does not render a dedicated trail-editing input. A human reviewer validates candidates and decides any later linking; no automatic cross-episode merging or linking exists. If a reviewer needs a dedicated UI control later, that is a separate change.

## 11. Transcript preparation

Preserves the existing Tapesearch provider evaluation (section 3) and authorized local VTT/SRT/TXT import support (section 4); no new provider or automatic acquisition was added.

- **Verified episode identity:** retain RSS GUID and deterministic `episode_id`; do not match on title alone; the Tapesearch `test` entry and unresolved show-notes entries are not canonical episodes.
- **Transcript provider provenance:** local imports record provider label, provider reference, `acquisition_method: "operator_local_import"`, the `local_import` object, and `retrieval_provenance` with `network_request: false`.
- **Timestamp locators:** prefer authorized VTT or SRT; TXT is allowed only when timestamp locators are not required. Locator types remain `timestamp`, `chunk`, `paragraph`; locators are validated against the normalized document.
- **Content fingerprints:** checksums, transcript SHA-256, normalized document SHA-256, and input fingerprints are retained. Unchanged bytes return `unchanged` with zero writes; changed bytes create a new revision.
- **Revision history:** earlier acquisition revisions, normalized revisions, and cache blobs are retained on change.
- **Speaker attribution uncertainty:** provider transcripts have no speaker labels; episode `speakers` stays empty and attribution remains unconfirmed unless independently verified.
- **Acquisition and processing authorization:** acquisition rights must be granted for `import-local`; processing rights must be granted for `normalize`; quotation remains zero words and publication remains blocked until recorded human decisions. Tapesearch terms permission is required for any use beyond limited-time caching or temporary analysis.
- **Do not bypass** missing rights decisions, access restrictions, provider limits, or publication safeguards; do not scrape, automate bulk downloads, or use the Tapesearch API without written permission.

## 12. Freebuff processing workflow (initial pilot)

The existing Research Studio guided workflow and `freebuff-interactive` worker are reused; no automatic session chaining and no unsupported CLI arguments are introduced.

- **Chronological order:** process S1E1, then S1E2, then S1E3. The podcast selection list sorts seasons and episodes by season and episode number, and job episode ordinals follow selection order. The operator must verify the job list shows S1E1, S1E2, S1E3 in that order.
- **One episode per initial worker assignment:** private workspace settings saved `batch_size: 1` on 2027-01-01 (changed from default 5), `session_budget_minutes: 45`, `max_attempts: 3`, adapter `freebuff-interactive`, template `research-extraction-pri5`. Confirm the Settings page shows batch size 1 before starting the batch. If changed, restore 1 for the pilot.
- **45-minute session budget:** retained. The prompt includes an internal cutoff; the worker must not start a new episode or chunk after the cutoff.
- **Partial chunk coverage and checkpoints:** the assignment includes the extraction chunk plan and assigned chunk indices; each proposal records exact `chunk_coverage` ranges. Incomplete coverage remains partial; checkpoints and queue state stay in the private state root.
- **Continuation prompts:** after import (and lease recovery when needed), use the explicit continuation prompt action for unfinished episodes/chunks only. Continuation prompts contain no prior conversation history and never reassign completed episodes.
- **Duplicate prevention:** per-episode input fingerprints and session prompt hashes, atomic proposal IDs/checksums, rejected overlapping chunk coverage, idempotent re-ingestion, and duplicate-signal review prevent duplicate extraction; re-running a completed episode is not part of the workflow.
- **Editorial state:** all accepted observations remain draft, pending editorial review, and publication-ineligible; only a human reviewer can change review or publication states.
- **Batch-size recommendation for the remainder of Season 1:** retain `batch_size: 1` for S1E4–S1E9. After reviewing the three pilot results (session duration, chunk completion, interruption/recovery rate, and review effort), the operator may consider `batch_size: 2` on a trial basis only if every pilot session completed full coverage with clear unused budget and acceptable quality; do not exceed 2 for Season 1 and never exceed the 45-minute budget.

## 13. Pilot acceptance criteria and current status

The pilot acceptance evaluation has **not been performed** because source permissions remain unknown and no transcript acquisition or processing has started. Acceptance must use recorded evidence after an authorized pilot; do not mark the pilot accepted without it.

| Criterion | How it will be evaluated | Required evidence | Current status |
|---|---|---|---|
| Research accuracy and usefulness | Human reviewer checks each observation against the assigned normalized source locator and the BHF research purpose. | Review decisions and reviewer notes; no unsupported claims. | Not evaluated; no transcript or observations. |
| Source grounding | Automated grounding inspection plus human review of speaker argument vs verified evidence. | Locator IDs, grounding status, evidence boundary notes; no invented citations. | Not evaluated. |
| Scripture mapping accuracy | Verify canonical references, explicit vs inferred relationship types, and no duplicated primary/related sets. | `scripture_relationships` and grounding checks in Review. | Not evaluated. |
| Subject classification | Verify shared 7 subject IDs and allowed 8 evidence classifications fit the observation. | Classification report and reviewer inspection. | Not evaluated. |
| Historical and theological qualification | Check speaker interpretation is distinguished from historical evidence and competing or scholarly perspectives. | `evidence_classifications`, `evidence_boundary_note`, `competing_interpretations`, `interpretive_qualifications`. | Not evaluated. |
| Timestamp and evidence locator accuracy | Spot-check timestamp/chunk/paragraph locators against normalized transcript and original authorized file. | Locator IDs and reviewer spot-check notes. | Not evaluated; no transcript or audio verification. |
| Cross-episode relationship quality | Verify explicit vs inferred candidate trails, preserved episode attribution, recurring passages, and no merged observations. | Trail candidates in Full observation JSON and reviewer assessment. | Not evaluated; only one-episode assignments exist after authorization. |
| Duplicate prevention | Confirm duplicate signals, dispositions, and idempotent re-import behavior. | Duplicate/conflict diagnostics and explicit dispositions. | Mechanism verified with synthetic fixtures only; real pilot not run. |
| Checkpoint and recovery behavior | Interrupt a session intentionally or let the budget end; verify partial coverage, lease recovery, continuation prompt for unfinished work only, and no completed reassignment. | Queue/session/checkpoint state and recovered run logs. | Mechanism covered by existing PRI5/PRI10B tests; real pilot not run. |
| Editorial review usability | Reviewer can inspect observations, locators, relationships, duplicates, and revision history and record decisions. | Review page evidence and decision audit trail. | Mechanism covered by existing console tests; real pilot not run. |

## 14. Rights decisions and outstanding authorization

No permission is claimed anywhere. Record each decision separately with an evidence reference, date, decision maker, scope, and limits.

| Decision / item | Current status | Required action |
|---|---|---|
| Publisher (Long Hollow Church) acquisition | `unknown` | Confirm legal rights holder and contact path; obtain written permission or legal determination for obtaining transcript source bytes. Public availability/RSS/subscription is not permission. |
| Publisher processing (local + AI-assisted) | `unknown` | Obtain written permission for local and AI-assisted research processing of transcript material. |
| Publisher quotation | `unknown` | Record explicit decision; default stays zero words. If allowed, record word limit and attribution requirements. |
| Publisher publication (derived research, including offline/PWA) | `unknown` | Record explicit channel/scope/attribution/review conditions; do not publish while unknown or denied. |
| Tapesearch terms decision | Not requested / not authorized | Obtain written exemption/permission for any scope beyond limited-time caching/temporary analysis (persistent local storage, research pipeline use, derived publication), or rely only on operator-assisted files under terms that permit it. Do not scrape, automate bulk downloads, or use the API without authorization. |
| Official transcript existence/format | Unknown | Confirm with publisher whether official verbatim transcripts exist and their format; show notes and discussion guides are not assumed to be transcripts. |
| Host/media-host allowlist and episode reference policy | Draft decision only | Confirm the three feed-declared dream.io media hosts and the metadata-only use of enclosure audio URLs as unique episode references (no per-episode official page exists). |
| Hosts, roles, publisher legal name, attribution wording | Partially observed | Confirm Robby Gallaty, Kandi Gallaty, Adam French roles, exact legal publisher/copyright wording, and required attribution text. |
| Season 1 show-notes S1E4 and Bonus #1 reconciliation | Unresolved | Confirm with the publisher whether "When the Bible Seems to Contradict Itself" was published and whether `BONUS - Listener Questions & Answers #1` (RSS S2E16; show notes Season 1 Bonus #1) belongs in the Season 1 backlog before expanding past S1E9. |
| Source ID literal | `forgotten-jesus` used in draft | If the literal `forgotten_jesus` is required, approve a schema/validation change; it was not made here. |

## 15. Exact commands and operator steps

### Launch Research Studio (from the worktree)

```sh
cd /Users/johnwalker/Documents/github/plaisio-forgotten-jesus
.venv/bin/python -m tools.research_console.server \
  --state-dir .bhf-data/forgotten-jesus-research \
  --host 127.0.0.1 \
  --port 8790
```

Open `http://127.0.0.1:8790/` and sign in with the local operator token printed
at startup (or stored privately in
`.bhf-data/forgotten-jesus-research/console/session_tokens.json`; never paste
the token into docs, commits, or forms). The startup must be run from the
worktree root so the private catalogue path resolves. Stop with `Ctrl+C`.

Validate the private draft registry at any time:

```sh
.venv/bin/python tools/podcast_research.py source validate \
  --registry .bhf-data/forgotten-jesus-research/console/registry.json \
  --base-dir . --json
```

### Exact operator steps to begin an authorized ingestion

Run these steps only after the four rights decisions, the Tapesearch/terms
decision, and the Season 1 reconciliation decisions are recorded in the private
registry (reviewer session on **Rights Management**, or an authorized private
registry edit), with evidence references and dates. Never run acquisition while
status is `unknown` or `denied`.

Initial pilot order: **S1E1 `forgotten-jesus:ep-6b4369ea4b31` → S1E2
`forgotten-jesus:ep-63f48390ea82` → S1E3 `forgotten-jesus:ep-ae05a8351ac9`**.
Keep `batch_size: 1` and the 45-minute session budget. The example below uses
S1E1; repeat the same authorized steps for S1E2 and S1E3.

1. **Record rights and owner decisions** in the private draft registry
   (acquisition, processing, quotation, publication; legal holder; Tapesearch
   terms decision; media-host allowlist/episode reference policy; attribution
   wording; Season 1 show-notes S1E4 and Bonus #1 reconciliation). Confirm this
   command reports valid:
   ```sh
   .venv/bin/python tools/podcast_research.py source validate \
     --registry .bhf-data/forgotten-jesus-research/console/registry.json \
     --base-dir . --json
   ```
2. **Obtain the authorized transcript file** by the method permitted in the
   recorded decisions. Do not automate Bulk download, scraping, or API use
   without written terms permission. Prefer timestamped VTT or SRT when
   authorized; keep the provider's original file unchanged.
3. **Place the file in the private import directory** for this source (never
   in Git, tracked directories, or shared folders):
   ```sh
   mkdir -p .bhf-data/forgotten-jesus-research/imports/forgotten-jesus
   cp /path/to/authorized-s1e1.srt \
     .bhf-data/forgotten-jesus-research/imports/forgotten-jesus/s1e1.srt
   ```
4. **Dry-run the local import** (zero writes, no network). Use the exact
   episode ID from section 8 / the private catalogue:
   ```sh
   .venv/bin/python tools/podcast_research.py import-local \
     --source forgotten-jesus \
     --episode forgotten-jesus:ep-6b4369ea4b31 \
     --file imports/forgotten-jesus/s1e1.srt \
     --provider tapesearch \
     --provider-reference https://www.tapesearch.com/episode/4TsHzzqSDkGNvuZo55yn4z \
     --registry .bhf-data/forgotten-jesus-research/console/registry.json \
     --base-dir . --state-dir .bhf-data/forgotten-jesus-research \
     --dry-run --json
   ```
   Confirm `status: "dry_run"`, `writes: 0`, the planned action
   `would_import_local_transcript`, and the expected checksum/content type. If
   the status is `blocked`, record the missing rights decision before
   continuing.
5. **Run the live local import** (same command without `--dry-run`). Confirm
   `status: "ok"`, `processed_count: 1`, and the returned `checksum_sha256`.
   Re-running the same file is idempotent (`unchanged`, `writes: 0`); changed
   bytes create a new revision while retaining earlier blobs/checkpoints.
6. **Normalize** the imported transcript (requires processing rights granted):
   ```sh
   .venv/bin/python tools/podcast_research.py normalize \
     --source forgotten-jesus \
     --episode forgotten-jesus:ep-6b4369ea4b31 \
     --registry .bhf-data/forgotten-jesus-research/console/registry.json \
     --base-dir . --state-dir .bhf-data/forgotten-jesus-research \
     --limit 5 --json
   ```
   Confirm `status: "ok"`, `transcript_sha256`, and `locator_types` includes
   `timestamp` for VTT/SRT. Processing rights missing returns `blocked` with no
   normalized document. Repeat steps 3–6 for S1E2
   (`forgotten-jesus:ep-63f48390ea82`) and S1E3
   (`forgotten-jesus:ep-ae05a8351ac9`) before starting the pilot batch.
7. **Reload Research Studio** with the launch command above. On **Settings**,
   confirm worker batch size is `1` and the session budget is `45` minutes. On
   **Podcasts → Forgotten Jesus**, verify S1E1, S1E2, and S1E3 show transcript
   accessible and normalization complete, select them in that order, and click
   **Start research batch**. On **Research**, confirm the job lists S1E1 →
   S1E2 → S1E3 in order; **Prepare Research** creates a prompt for the earliest
   unfinished episode only (S1E1) because batch size is 1.
8. **Run Freebuff manually** as an operator-attended session. Use the prompt
   copied from Research Studio, the documented launch command
   `freebuff --cwd .`, and documented flags only (`--continue`, `--cwd`,
   `--trust-agents`, `--version`, `--help`). Assign one episode only, keep the
   session within the 45-minute budget/internal cutoff, and have the worker
   write one complete atomic JSON proposal per assigned episode into the job
   inbox; never paste transcripts or credentials into the console. If the
   session stops early or reaches the cutoff, preserve partial chunk coverage,
   import complete proposals, recover the lease if needed, and generate a
   continuation prompt for unfinished chunks or episodes only. After S1E1 is
   complete and ingested, the next prepared prompt assigns S1E2; then S1E3.
9. **Import Results explicitly** on **Research** (bounded read-only polling may
   reveal the explicit import form; it never imports automatically). Confirm
   the summary (accepted/duplicate/quarantined/rejected/errors). Accepted
   observations stay draft, pending, and publication-ineligible.
10. **Review** observations as a human reviewer on `/review`; only a human
    reviewer can approve/edit/reject/withhold. **Publish** readiness remains
    fail-closed until rights, review, artifact, and verification gates pass;
    Git publication remains separately authorized on the operator `/git` page.

## 16. Verification results

### Checks run in this chronological-pilot revision (2027-01-01)

| Check | Command / scope | Result |
|---|---|---|
| Private registry validation | `tools/podcast_research.py source validate --registry .bhf-data/forgotten-jesus-research/console/registry.json --base-dir . --json` | Valid, 0 errors, 2 sources, 661 episodes. |
| Private workspace pilot settings | `ConsoleConfig.load_settings()` against `.bhf-data/forgotten-jesus-research` | `batch_size: 1`, `session_budget_minutes: 45`, `max_attempts: 3`, `default_adapter: "freebuff-interactive"`, `default_template_id: "research-extraction-pri5"`. |
| Season 1 derived episode identity check | `derive_episode_id(...)` for every catalogue episode using the private registry policy | All 182 episode IDs matched their RSS GUID; Season 1 has 9 numbered episodes. |
| Season 1 source reconciliation | Manual comparison of official RSS feed, official Season 1 show-notes page, and Tapesearch page 5 metadata only | S1E1–S1E3 aligned; show-notes S1E4 absent from RSS/Tapesearch; show-notes S1E5–S1E10 offset +1 vs RSS; Bonus #1 container mismatch recorded; Tapesearch 183 vs RSS 182 unchanged. |
| Diff hygiene | `git diff --check` | Passed. |
| Working tree scope | `git status --short` | Only `docs/podcast-ingestion-forgotten-jesus-onboarding-report.md` changed; private state is ignored. |

No tracked implementation, template, validator, or taxonomy code changed in this
revision; only the report and private workspace `settings.json` changed. No
targeted test suite was run for this revision. The earlier preparation
checkpoint recorded the following checks; they were not rerun here:

### Previously recorded preparation-checkpoint checks (not rerun in this revision)

| Check | Command / scope | Result |
|---|---|---|
| Research Studio startup/pages | Private server on `127.0.0.1:8790`; `/healthz`, `/`, `/podcasts`, `/research`, `/review`, `/publish`, `/settings`, `/settings/smoke`, `/episodes`, `/registry` | `/healthz` and all authenticated pages returned HTTP 200; Forgotten Jesus source card, seasons 1–8, 182 episodes, blocked rights/normalization states verified; workspace identified as real private workspace (not demo). |
| New PRI10C tests | `pytest -q tests/test_podcast_research_pri10c_forgotten_jesus.py` | 6 passed. |
| Podcast PRI2–PRI10C suite | `pytest -q tests/test_podcast_research_pri2.py ... pri10b.py pri10c_forgotten_jesus.py` | **224 passed**, 1 Starlette deprecation warning, 129.15s. |
| Security/packaging suites | `pytest -q tests/test_security_hardening.py tests/test_vercel_packaging.py tests/test_docker_compose.py tests/test_project_dependencies.py` | **28 passed** in 13.62s. |
| CKP2–CKP5/unified performance | `pytest -q tests/test_ckp2_study_db_performance.py tests/test_ckp3_inventory_signature.py tests/test_ckp3_projection_performance.py tests/test_ckp3_provider_acquisition.py tests/test_ckp4_research_index.py tests/test_ckp5_storage_and_scripture.py tests/test_unified_research_performance.py` | **37 passed** in 2.51s. |
| Framework validation | `tools/validate.py framework/` | OK, **94 modules valid**. |
| Podcast fixtures | `tools/podcast_research.py fixtures validate` | Valid, 0 errors. |
| Naked Bible preservation | `scripts/validate_naked_bible_artifacts.py`; `tools/naked_bible_research.py validate` | Valid artifacts, `errors: []`; 479 episodes/610 observations all draft, 0 approved; no Naked Bible files changed. |
| NE-9C/NE-10 compatibility | `tools/validate_ne9c_current_compatibility.py` | `validation_status: "passed"` (44 verified bridges, 431 runtime curation objects). |
| Private data/deployment exclusions | `.gitignore` (`.bhf-data/*`), `.vercelignore`, `.dockerignore`, `vercel.json`; packaging tests | Private state/imports/registry/catalogue are ignored and excluded; no private data staged. |

No CKL scholarship, Lexicon data, reader functionality, public podcast
research, Naked Bible artifacts, or existing public runtime source registry
was modified. `framework/research/podcasts/sources.json` and
`bhf_web/data/podcast_public_sources.json` remain unchanged.

### Remaining limitations and intentional non-actions

- No real Forgotten Jesus transcript was downloaded, imported, normalized, or
  extracted in either checkpoint; the pilot remains blocked by rights decisions.
- Tapesearch full transcript quality, speaker attribution, timestamp accuracy,
  and completeness are unverified; the catalogue shows 183 entries against 182
  RSS items, including an unresolved extra `test` entry.
- No official per-episode page or official transcript link was found; the
  draft uses feed enclosure URLs as unique episode references pending owner
  confirmation.
- Season 1 show-notes S1E4 "When the Bible Seems to Contradict Itself" has no
  observed RSS/Tapesearch episode, and `BONUS - Listener Questions & Answers #1`
  has conflicting RSS/show-notes/Tapesearch season placement; both await owner
  reconciliation.
- Timestamped JSON input is not implemented; it becomes relevant only if the
  Tapesearch API is authorized in writing.
- No real Freebuff session was started; actual operator-attended synthetic
  smoke execution and real pilot extraction remain outstanding.
- The standard Review page does not expose a dedicated trail-editing input;
  candidate research trail relationships remain in the observation record and
  Full observation JSON. No UI or automatic cross-episode linking was added.
- No browser regression (Playwright Chromium/WebKit/Selenium), Docker build, or
  production deployment check was run for this checkpoint (intentionally, per
  the preparation-checkpoint instructions).
- Hosted Vercel verification was not attempted; private state remains local
  and ignored.
- Nothing was published, merged, or promoted; PR #148 remains a draft; no other
  worktree, branch, or PR was created; BEMA onboarding was not started.

### Exact next operator action

The owner must record written decisions for the publisher's four rights
decisions (acquisition, processing, quotation, publication), the Tapesearch
terms decision, the feed media-host allowlist / unique episode reference
policy, host/attribution metadata, and the Season 1 show-notes S1E4 / Bonus #1
reconciliation. Record those decisions with evidence references and dates in
the private draft registry, re-run `source validate`, then prepare an authorized
VTT/SRT transcript file for S1E1 first in the private import
directory and run the dry-run `import-local` command from section 15. Repeat
for S1E2 and S1E3 before starting the pilot batch with batch size 1. Until then
the workspace must remain metadata-only and blocked.
