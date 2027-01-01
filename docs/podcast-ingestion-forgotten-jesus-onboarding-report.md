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
   seasons 3–8. Season 1 show notes list ten PDF resources (S1E1–S1E10),
   including "When the Bible Seems to Contradict Itself", while RSS has
   S1E1–S1E9; titles after that are offset by one. Season 6 guides include
   `Easter Bonus #1` and `Easter Bonus #2` between numbered episodes, while RSS
   carries them as S6E20 and S6E21. The season 8 discussion-guide page lists 17
   PDF resources, while RSS has 19 episodes (latest items S8E18 and S8E19 are
   absent from the observed guide list). Show-note and discussion-guide PDFs
   were not downloaded and are not treated as transcripts.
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

- **Session budget:** private workspace settings saved explicitly:
  `session_budget_minutes: 45` (allowed range 45–50), `batch_size: 5`,
  `max_attempts: 3`, `default_adapter: "freebuff-interactive"`,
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

## 8. Pilot preparation (three recommended episodes)

Selection uses only public RSS metadata; no transcript content was read. Full
pilot plan:

| # | Episode (metadata) | Episode ID | Why selected |
|---|---|---|---|
| 1 | **S2E12 False Messiahs And False Hope** — 2023-06-05, 24:24, GUID `https://videopodcasts.s3.us-east-005.dream.io/ForgottenJesus_S2E12_Final.mp3` | `forgotten-jesus:ep-bb78cf181989` | Exercises historical and cultural context: description explicitly covers the Maccabean revolt (167 BC) through the AD 70 Temple destruction, false messiahs, Jewish history, and John the Baptist — Second Temple Judaism, messianic themes, and historical context. |
| 2 | **S3E4 The miraculous connections between Jesus and Isaac - (Genesis 22:1-14)** — 2023-08-28, 28:45, GUID `https://videopodcasts.s3.us-east-005.dream.io/Episode%2029%20%28S03E04%29%20Scott%20A.mp3` | `forgotten-jesus:ep-f37d4c0f1b27` | Exercises Old Testament and New Testament connections: explicit Genesis 22:1-14 and Matthew context, typological/messianic connections and comparative context. |
| 3 | **S3E7 Four Unexpected Women In The Genealogy Of Jesus - (Matthew 1:1-17)** — 2023-09-18, 24:18, GUID `https://videopodcasts.s3.us-east-005.dream.io/Episode%2032%20%28S03E07%29%20Scott%20A.mp3` | `forgotten-jesus:ep-28c50eaa82e0` | Exercises multiple Scripture references and research classifications: Matthew 1:1-17 plus the four named women in the genealogy with cross-Testament backgrounds, literary structure, historical/cultural context, and potential competing interpretations. |

The same episode IDs are recorded in
`.bhf-data/forgotten-jesus-research/workspace/forgotten-jesus-episodes.json`
and can be listed with `source list` / Research Studio; they are deterministic
from the GUID under the `forgotten-jesus:ep-` policy. All three episodes have
RSS descriptions and durations under 30 minutes, which fits a 45-minute session
budget.

### Pilot plan and rights gates

1. Metadata-only entry is prepared for all 182 episodes; pilot uses the three
   episodes above.
2. Do not acquire or import transcripts for the pilot until:
   - acquisition, processing, quotation, and publication rights are recorded
     separately with evidence references and dates; and
   - if Tapesearch is the source, written Tapesearch terms exemption/permission
     is recorded for persistent storage/derived use; and
   - owner confirms the feed media-host allowlist and the unique
     episode-reference policy.
3. After authorization, the operator imports each authorized transcript file
   locally with `import-local` (dry-run first), normalizes it, and selects only
   normalized episodes in Research Studio.
4. Workflow verification until then uses synthetic fixtures: the new PRI10C
   tests and existing PRI5/PRI10B tests verify prompt generation, atomic
   proposal inbox, explicit ingestion, editorial review, and publication gates
   without real material. No real transcript acquisition or extraction was run.
5. Quotation remains zero words; publication remains blocked; any derived
   observations would stay draft/pending/publication-ineligible until human
   review and publication gates pass.

## 9. Rights decisions still required

No permission is claimed anywhere. Record each decision separately with an
evidence reference, date, decision maker, scope, and limits.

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
| Source ID literal | `forgotten-jesus` used in draft | If the literal `forgotten_jesus` is required, approve a schema/validation change; it was not made here. |

## 10. Exact commands and operator steps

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

Run these steps only after the four rights decisions and the Tapesearch/terms
decision are recorded in the private registry (reviewer session on **Rights
Management**, or an authorized private registry edit), with evidence
references and dates. Never run acquisition while status is `unknown` or
`denied`.

1. **Record rights and owner decisions** in the private draft registry
   (acquisition, processing, quotation, publication; legal holder; Tapesearch
   terms decision; media-host allowlist/episode reference policy; attribution
   wording). Confirm this command reports valid:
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
   cp /path/to/authorized-s2e12.srt \
     .bhf-data/forgotten-jesus-research/imports/forgotten-jesus/s2e12.srt
   ```
4. **Dry-run the local import** (zero writes, no network). Replace the episode
   ID with the exact ID from the private catalogue/Research Studio:
   ```sh
   .venv/bin/python tools/podcast_research.py import-local \
     --source forgotten-jesus \
     --episode <episode-id> \
     --file imports/forgotten-jesus/s2e12.srt \
     --provider tapesearch \
     --provider-reference https://www.tapesearch.com/episode/<episode-uid> \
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
     --episode <episode-id> \
     --registry .bhf-data/forgotten-jesus-research/console/registry.json \
     --base-dir . --state-dir .bhf-data/forgotten-jesus-research \
     --limit 5 --json
   ```
   Confirm `status: "ok"`, `transcript_sha256`, and `locator_types` includes
   `timestamp` for VTT/SRT. Processing rights missing returns `blocked` with no
   normalized document.
7. **Start/reload Research Studio** with the launch command above. On
   **Podcasts → Forgotten Jesus**, verify the episode shows transcript
   accessible and normalization complete, select the normalized pilot episodes,
   and use **Prepare Research** to create the session prompt.
8. **Run Freebuff manually** as an operator-attended session. Use the prompt
   copied from Research Studio, the documented launch command
   `freebuff --cwd .`, and documented flags only (`--continue`, `--cwd`,
   `--trust-agents`, `--version`, `--help`). Keep the session within the
   45-minute budget/internal cutoff. Have the worker write one complete atomic
   JSON proposal per assigned episode into the job inbox; never paste
   transcripts or credentials into the console.
9. **Import Results explicitly** on **Research** (bounded read-only polling may
   reveal the explicit import form; it never imports automatically). Confirm
   the summary (accepted/duplicate/quarantined/rejected/errors). Accepted
   observations stay draft, pending, and publication-ineligible.
10. **Review** observations as a human reviewer on `/review`; only a human
    reviewer can approve/edit/reject/withhold. **Publish** readiness remains
    fail-closed until rights, review, artifact, and verification gates pass;
    Git publication remains separately authorized on the operator `/git` page.

## 11. Verification results

All commands were run from the worktree root.

| Check | Command / scope | Result |
|---|---|---|
| Private registry validation | `tools/podcast_research.py source validate --registry .bhf-data/forgotten-jesus-research/console/registry.json --base-dir . --json` | Valid, 0 errors, 2 sources, 661 episodes. |
| Research Studio startup/pages | Private server on `127.0.0.1:8790`; `/healthz`, `/`, `/podcasts`, `/research`, `/review`, `/publish`, `/settings`, `/settings/smoke`, `/episodes`, `/registry` | `/healthz` and all authenticated pages returned HTTP 200; Forgotten Jesus source card, seasons 1–8, 182 episodes, blocked rights/normalization states verified; workspace identified as real private workspace (not demo). |
| New PRI10C tests | `pytest -q tests/test_podcast_research_pri10c_forgotten_jesus.py` | 6 passed. |
| Podcast PRI2–PRI10C suite | `pytest -q tests/test_podcast_research_pri2.py ... pri10b.py pri10c_forgotten_jesus.py` | **224 passed**, 1 Starlette deprecation warning, 129.15s. |
| Security/packaging suites | `pytest -q tests/test_security_hardening.py tests/test_vercel_packaging.py tests/test_docker_compose.py tests/test_project_dependencies.py` | **28 passed** in 13.62s. |
| CKP2–CKP5/unified performance | `pytest -q tests/test_ckp2_study_db_performance.py tests/test_ckp3_inventory_signature.py tests/test_ckp3_projection_performance.py tests/test_ckp3_provider_acquisition.py tests/test_ckp4_research_index.py tests/test_ckp5_storage_and_scripture.py tests/test_unified_research_performance.py` | **37 passed** in 2.51s. |
| Framework validation | `tools/validate.py framework/` | OK, **94 modules valid**. |
| Podcast fixtures | `tools/podcast_research.py fixtures validate` | Valid, 0 errors. |
| Naked Bible preservation | `scripts/validate_naked_bible_artifacts.py`; `tools/naked_bible_research.py validate` | Valid artifacts, `errors: []`; 479 episodes/610 observations all draft, 0 approved; no Naked Bible files changed. |
| NE-9C/NE-10 compatibility | `tools/validate_ne9c_current_compatibility.py` | `validation_status: "passed"` (44 verified bridges, 431 runtime curation objects). |
| Private data/deployment exclusions | `.gitignore` (`.bhf-data/*`), `.vercelignore`, `.dockerignore`, `vercel.json`; `git status --short`; packaging tests | Private state/imports/registry/catalogue are ignored and excluded; tracked changes limited to source, tests, and documentation below; no private data staged. |
| Diff hygiene | `git diff --check` | Passed. |

No CKL scholarship, Lexicon data, reader functionality, public podcast
research, Naked Bible artifacts, or existing public runtime source registry
was modified. `framework/research/podcasts/sources.json` and
`bhf_web/data/podcast_public_sources.json` remain unchanged.

### Remaining limitations and intentional non-actions

- No real Forgotten Jesus transcript was downloaded, imported, normalized, or
  extracted; all ingestion work used synthetic fixtures.
- Tapesearch full transcript quality, speaker attribution, timestamp accuracy,
  and completeness are unverified; the catalogue shows 183 entries against 182
  RSS items, including an unresolved extra `test` entry.
- No official per-episode page or official transcript link was found; the
  draft uses feed enclosure URLs as unique episode references pending owner
  confirmation.
- Timestamped JSON input is not implemented; it becomes relevant only if the
  Tapesearch API is authorized in writing.
- No real Freebuff session was started; actual operator-attended synthetic
  smoke execution and real pilot extraction remain outstanding.
- No browser regression (Playwright Chromium/WebKit/Selenium), Docker build, or
  production deployment check was run for this checkpoint (intentionally, per
  the preparation-checkpoint instructions).
- Hosted Vercel verification was not attempted; private state remains local
  and ignored.
- Nothing was published, merged, or promoted; no PR was opened for other
  worktrees; BEMA onboarding was not started.

### Exact next operator action

The owner must record written decisions for the publisher's four rights
decisions (acquisition, processing, quotation, publication) and the Tapesearch
terms decision, and confirm the feed media-host allowlist / unique episode
reference policy and host/attribution metadata. Record those decisions with
evidence references and dates in the private draft registry, re-run
`source validate`, then prepare an authorized VTT/SRT transcript file in the
private import directory and run the dry-run `import-local` command from
section 10. Until then the workspace must remain metadata-only and blocked.
