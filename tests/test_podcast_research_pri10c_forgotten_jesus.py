"""PRI10C onboarding support tests using synthetic fixtures only.

Covers generic RSS iTunes season/episode metadata, distinct-GUID handling for
feeds that reuse one generic site link, SRT/VTT timestamp normalization, and
authorized operator-assisted local transcript imports with rights gating,
provenance, idempotency, revision history, and normalization handoff.

No real source, transcript, account, or research state is used.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from framework.research.podcasts.adapters import GenericRssHtmlAdapter, parse_feed
from framework.research.podcasts.fetching import FixtureTransport, SafeFetcher
from framework.research.podcasts.pipeline import run_local_import, run_normalization
from framework.research.podcasts.storage import StateStore
from framework.research.podcasts.transcript import normalize_transcript
from framework.research.podcasts.validators import find_source, validate_locator

ROOT = Path(__file__).resolve().parents[1]
PRI4_REGISTRY = ROOT / "tests/fixtures/podcast_research/pri4/registry.json"

FEED_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
<title>Shared Link Podcast (synthetic)</title>
<link>https://podcast.example.invalid</link>
<item>
<title>S1E1 Synthetic Shared Link Episode One</title>
<link>https://podcast.example.invalid</link>
<guid>https://media.example.invalid/episode-0001.mp3</guid>
<pubDate>Tue, 03 Jan 2023 12:01:00 -0600</pubDate>
<description>Synthetic first episode description.</description>
<enclosure url="https://media.example.invalid/episode-0001.mp3" type="audio/mpeg"/>
<itunes:duration>25:04</itunes:duration>
<itunes:season>1</itunes:season>
<itunes:episode>1</itunes:episode>
</item>
<item>
<title>S2E4 Synthetic Shared Link Episode Two</title>
<link>https://podcast.example.invalid</link>
<guid>https://media.example.invalid/episode-0002.mp3</guid>
<pubDate>Tue, 10 Jan 2023 12:01:00 -0600</pubDate>
<description>Synthetic second episode description.</description>
<enclosure url="https://media.example.invalid/episode-0002.mp3" type="audio/mpeg"/>
<itunes:duration>31:08</itunes:duration>
<itunes:season>2</itunes:season>
<itunes:episode>4</itunes:episode>
</item>
</channel>
</rss>
"""

SRT_TRANSCRIPT = """1
00:00:01,000 --> 00:00:04,500
Synthetic SRT opening cue.

2
00:00:05,250 --> 00:00:09,000
Synthetic SRT second cue
with a wrapped source line.
"""

VTT_TRANSCRIPT = """WEBVTT

NOTE synthetic production note
This note is not transcript text.

Opening cue identifier
00:00.000 --> 00:03.000 align:start
Synthetic VTT opening cue.

00:04.500 --> 00:07.000
Synthetic VTT closing cue.
"""


def fixed_clock() -> datetime:
    return datetime(2027, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def pri4_source() -> dict[str, Any]:
    registry = json.loads(PRI4_REGISTRY.read_text(encoding="utf-8"))
    source = find_source(registry, "pri4-workshop")
    assert source is not None
    return copy.deepcopy(source)


def import_fixture(store: StateStore, source_id: str, name: str, data: bytes) -> Path:
    path = store.root / "imports" / source_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def snapshot_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_rss_feed_parses_itunes_season_episode_and_keeps_distinct_guid_items_with_shared_link(tmp_path):
    source = {
        "source_id": "synthetic-shared-link",
        "official_hosts": ["podcast.example.invalid", "media.example.invalid"],
        "podcast": {"rss_feed_url": "https://podcast.example.invalid/feed.xml"},
    }
    candidates, rejected = parse_feed(FEED_XML.encode("utf-8"), source=source, feed_url="https://podcast.example.invalid/feed.xml")
    assert rejected == []
    assert len(candidates) == 2
    assert [candidate["season_number"] for candidate in candidates] == [1, 2]
    assert [candidate["episode_number"] for candidate in candidates] == [1, 4]
    assert {candidate["episode_url"] for candidate in candidates} == {"https://podcast.example.invalid"}
    assert len({candidate["source_guid"] for candidate in candidates}) == 2
    assert all(candidate["media_url"] == candidate["source_guid"] for candidate in candidates)

    transport = FixtureTransport(
        {
            "https://podcast.example.invalid/feed.xml": {
                "status": 200,
                "headers": {"Content-Type": "application/rss+xml; charset=utf-8"},
                "body": FEED_XML,
            }
        },
        base_dir=tmp_path,
    )
    fetcher = SafeFetcher(
        transport=transport,
        resolver=lambda host: ["93.184.216.34"],
        clock=fixed_clock,
        max_retries=0,
        sleep=lambda seconds: None,
    )
    adapter = GenericRssHtmlAdapter()
    discovery = adapter.discover(source, fetcher)
    assert len(discovery.episodes) == 2
    assert {candidate["source_guid"] for candidate in discovery.episodes} == {
        "https://media.example.invalid/episode-0001.mp3",
        "https://media.example.invalid/episode-0002.mp3",
    }
    assert sorted((candidate["season_number"], candidate["episode_number"]) for candidate in discovery.episodes) == [(1, 1), (2, 4)]


def test_srt_and_vtt_normalization_preserve_timestamps_and_drop_cue_markup():
    source = {"official_hosts": ["teaching.example.invalid"]}
    for content_type, data, expected_paragraphs, expected_spans in (
        (
            "application/x-subrip",
            SRT_TRANSCRIPT.encode("utf-8"),
            ["Synthetic SRT opening cue.", "Synthetic SRT second cue with a wrapped source line."],
            [("00:00:01", "00:00:04"), ("00:00:05", "00:00:09")],
        ),
        (
            "text/vtt",
            VTT_TRANSCRIPT.encode("utf-8"),
            ["Synthetic VTT opening cue.", "Synthetic VTT closing cue."],
            [("00:00", "00:03"), ("00:04", "00:07")],
        ),
    ):
        episode = {
            "episode_id": f"example:ep-{content_type.split('/')[-1]}",
            "duration_seconds": 120,
            "transcript": {
                "availability": "accessible",
                "official_url": "https://teaching.example.invalid/transcripts/0001.txt",
                "locator_types": ["timestamp", "chunk", "paragraph"],
                "authorized_source_reference": None,
            },
        }
        document = normalize_transcript(
            data,
            source_id="example",
            episode_id=episode["episode_id"],
            source_origin_url="https://teaching.example.invalid/transcripts/0001.txt",
            content_type=content_type,
            episode=episode,
            source=source,
        )
        assert "timestamp" in document["locator_types"]
        assert [paragraph["text"] for paragraph in document["paragraphs"]] == expected_paragraphs
        assert all("-->" not in paragraph["text"] for paragraph in document["paragraphs"])
        assert all(paragraph["text"] not in {"1", "2"} for paragraph in document["paragraphs"])
        timestamp_locators = [locator for locator in document["locators"] if locator["type"] == "timestamp"]
        assert [(locator["start"], locator.get("end")) for locator in timestamp_locators] == expected_spans
        for locator in document["locators"]:
            assert validate_locator(locator, source=source, episode=episode) == []
    repeated = normalize_transcript(
        SRT_TRANSCRIPT.encode("utf-8"),
        source_id="example",
        episode_id="example:ep-srt",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.txt",
        content_type="application/x-subrip",
    )
    assert repeated == normalize_transcript(
        SRT_TRANSCRIPT.encode("utf-8"),
        source_id="example",
        episode_id="example:ep-srt",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.txt",
        content_type="application/x-subrip",
    )


def test_local_import_blocks_without_acquisition_rights_and_dry_run_writes_nothing(tmp_path):
    source = pri4_source()
    source["rights"]["acquisition"] = {
        "status": "unknown",
        "scope": "Synthetic acquisition rights not decided.",
        "evidence_ref": None,
        "decided_at": None,
        "decided_by": None,
        "notes": "Synthetic rights block for PRI10C tests.",
    }
    episode_id = source["episodes"][0]["episode_id"]
    store = StateStore(tmp_path / "state")
    import_fixture(store, source["source_id"], "episode.txt", b"Synthetic local transcript text.\n")
    before = snapshot_tree(store.root)
    dry = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=f"imports/{source['source_id']}/episode.txt",
        clock=fixed_clock,
        dry_run=True,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert dry["status"] == "blocked"
    assert dry["writes"] == 0
    assert dry["planned"][0]["action"] == "blocked_acquisition_not_authorized"
    assert snapshot_tree(store.root) == before
    live = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=f"imports/{source['source_id']}/episode.txt",
        clock=fixed_clock,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert live["status"] == "blocked"
    assert live["blocked_count"] == 1
    assert not (store.root / "cache").exists()
    checkpoint = store.latest_checkpoint(source["source_id"], "acquisition", episode_id)
    assert checkpoint is not None and checkpoint["status"] == "blocked"


def test_local_import_rejects_unsafe_paths_and_unsupported_files(tmp_path):
    source = pri4_source()
    episode_id = source["episodes"][0]["episode_id"]
    store = StateStore(tmp_path / "state")
    import_fixture(store, source["source_id"], "episode.txt", b"Synthetic local transcript text.\n")
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"Synthetic outside transcript text.\n")
    symlink = store.root / "imports" / source["source_id"] / "linked.txt"
    symlink.symlink_to(outside)
    unsupported = import_fixture(store, source["source_id"], "episode.exe", b"Synthetic unsupported file.\n")

    def run(path: Any) -> dict[str, Any]:
        return run_local_import(
            source,
            store=store,
            episode_id=episode_id,
            file_path=path,
            clock=fixed_clock,
            dry_run=True,
        )

    assert run(outside)["error"]["code"] == "LOCAL_IMPORT_PATH_UNSAFE"
    assert run(symlink)["error"]["code"] == "LOCAL_IMPORT_PATH_UNSAFE"
    assert run(f"imports/{source['source_id']}/../../outside.txt")["error"]["code"] == "LOCAL_IMPORT_PATH_UNSAFE"
    assert run(unsupported)["error"]["code"] == "TRANSCRIPT_UNSUPPORTED"
    assert run(store.root / "imports" / source["source_id"] / "missing.txt")["error"]["code"] == "LOCAL_IMPORT_FILE_MISSING"


def test_local_import_provenance_idempotency_revision_history_and_normalization(tmp_path):
    source = pri4_source()
    source_id = source["source_id"]
    episode_id = source["episodes"][0]["episode_id"]
    store = StateStore(tmp_path / "state")
    file_path = import_fixture(store, source_id, "episode.srt", SRT_TRANSCRIPT.encode("utf-8"))
    relative = f"imports/{source_id}/episode.srt"
    before = snapshot_tree(store.root)
    dry = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=relative,
        clock=fixed_clock,
        dry_run=True,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert dry["status"] == "dry_run"
    assert dry["planned"][0]["action"] == "would_import_local_transcript"
    assert dry["planned"][0]["content_type"] == "application/x-subrip"
    assert dry["planned"][0]["checksum_sha256"] == hashlib.sha256(file_path.read_bytes()).hexdigest()
    assert snapshot_tree(store.root) == before

    first = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=relative,
        clock=fixed_clock,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert first["status"] == "ok"
    assert first["processed_count"] == 1
    assert first["network_requests"] == 0
    result = first["results"][0]
    assert result["status"] == "complete"
    assert result["revision"] == 1
    assert result["content_type"] == "application/x-subrip"
    assert result["origin_url"] == "https://workshop.example.invalid/transcripts/0001.txt"
    manifest = store.load_cache_manifest(source_id)
    assert len(manifest["entries"]) == 1
    entry = manifest["entries"][0]
    assert entry["acquisition_method"] == "operator_local_import"
    assert entry["local_import"]["provider"] == "synthetic-provider"
    assert entry["local_import"]["provider_reference"] == "https://provider.example.invalid/episode/1"
    assert entry["local_import"]["operator_supplied"] is True
    assert entry["retrieval_provenance"]["network_request"] is False
    assert entry["rights_decision_reference"]["status"] == "granted"
    assert entry["checksum_sha256"] == hashlib.sha256(SRT_TRANSCRIPT.encode("utf-8")).hexdigest()
    first_checkpoint = store.latest_checkpoint(source_id, "acquisition", episode_id)
    assert first_checkpoint is not None and first_checkpoint["status"] == "complete"
    assert first_checkpoint["details"]["acquisition_method"] == "operator_local_import"
    assert first_checkpoint["details"]["provider"] == "synthetic-provider"

    unchanged = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=relative,
        clock=fixed_clock,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert unchanged["status"] == "ok"
    assert unchanged["writes"] == 0
    assert unchanged["processed_count"] == 0
    assert unchanged["skipped_count"] == 1
    assert unchanged["results"][0]["status"] == "unchanged"
    assert len(store.list_checkpoint_records(source_id, "acquisition", episode_id)) == 1

    changed_data = SRT_TRANSCRIPT.replace("Synthetic SRT opening cue.", "Synthetic SRT opening cue revised.").encode("utf-8")
    file_path.write_bytes(changed_data)
    changed = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=relative,
        clock=fixed_clock,
        provider="synthetic-provider",
        provider_reference="https://provider.example.invalid/episode/1",
    )
    assert changed["status"] == "ok"
    assert changed["results"][0]["status"] == "complete"
    assert changed["results"][0]["revision"] == 2
    assert changed["results"][0]["checksum_sha256"] == hashlib.sha256(changed_data).hexdigest()
    records = store.list_checkpoint_records(source_id, "acquisition", episode_id)
    assert sorted(record["revision"] for record in records) == [1, 2]
    assert len(store.load_cache_manifest(source_id)["entries"]) == 2
    old_blob = store.cache_blob_path(source_id, hashlib.sha256(SRT_TRANSCRIPT.encode("utf-8")).hexdigest())
    new_blob = store.cache_blob_path(source_id, hashlib.sha256(changed_data).hexdigest())
    assert old_blob.is_file() and new_blob.is_file()

    normalized = run_normalization(
        source,
        store=store,
        clock=fixed_clock,
        limit=5,
        only_episode=episode_id,
        base_dir=ROOT,
    )
    assert normalized["status"] == "ok"
    assert normalized["processed_count"] == 1
    assert normalized["results"][0]["transcript_sha256"] == hashlib.sha256(changed_data).hexdigest()
    assert "timestamp" in normalized["results"][0]["locator_types"]
    normalization_checkpoint = store.latest_checkpoint(source_id, "normalization", episode_id)
    assert normalization_checkpoint is not None and normalization_checkpoint["status"] == "complete"
    assert normalization_checkpoint["details"]["source_origin_url"] == "https://workshop.example.invalid/transcripts/0001.txt"
    assert normalization_checkpoint["details"]["transcript_sha256"] == hashlib.sha256(changed_data).hexdigest()
    document_paths = store.list_normalized_documents(source_id)
    assert len(document_paths) == 1
    document = json.loads(document_paths[0].read_text(encoding="utf-8"))
    assert "Synthetic SRT opening cue revised." in document["normalized_text"]
    assert "1\n00:00:01" not in document["normalized_text"]


def test_local_import_does_not_bypass_missing_processing_rights(tmp_path):
    source = pri4_source()
    source_id = source["source_id"]
    episode_id = source["episodes"][0]["episode_id"]
    source["rights"]["processing"] = {
        "status": "unknown",
        "scope": "Synthetic processing rights not decided.",
        "evidence_ref": None,
        "decided_at": None,
        "decided_by": None,
        "notes": "Synthetic rights block for PRI10C tests.",
    }
    store = StateStore(tmp_path / "state")
    import_fixture(store, source_id, "episode.txt", b"Synthetic local transcript text.\n")
    imported = run_local_import(
        source,
        store=store,
        episode_id=episode_id,
        file_path=f"imports/{source_id}/episode.txt",
        clock=fixed_clock,
    )
    assert imported["status"] == "ok"
    blocked = run_normalization(
        source,
        store=store,
        clock=fixed_clock,
        limit=5,
        only_episode=episode_id,
        base_dir=ROOT,
    )
    assert blocked["status"] == "blocked"
    assert blocked["processed_count"] == 0
    assert store.list_normalized_documents(source_id) == []
