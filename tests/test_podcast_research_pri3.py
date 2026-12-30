"""PRI3 tests for resumable discovery, verification, acquisition, normalization.

All network traffic uses synthetic fixtures and mocked transports. No real
transcript is acquired, no real source is contacted, and all state is written
under temporary directories or ignored local state.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from framework.research.podcasts.adapters import (
    AdapterError,
    GenericRssHtmlAdapter,
    NakedBibleReadOnlyAdapter,
    get_adapter,
    parse_episode_html,
    parse_feed,
    parse_html_archive,
)
from framework.research.podcasts.fetching import (
    FetchError,
    FixtureTransport,
    SafeFetcher,
    TransportError,
    TransportResponse,
)
from framework.research.podcasts.fingerprints import episode_fingerprint
from framework.research.podcasts.pipeline import (
    recover_state,
    run_acquisition,
    run_discovery,
    run_normalization,
    run_verification,
)
from framework.research.podcasts.security import (
    SecurityError,
    parse_xml_safely,
    resolve_relative_file,
    safe_join,
    validate_url,
)
from framework.research.podcasts.storage import (
    StateStore,
    atomic_write_json,
    resolve_state_root,
)
from framework.research.podcasts.transcript import (
    NORMALIZATION_VERSION,
    TranscriptError,
    normalize_transcript,
)
from framework.research.podcasts.validators import (
    find_source,
    load_source_episodes,
    validate_episode,
    validate_locator,
    validate_registry,
)
import framework.research.podcasts.storage as storage_module

ROOT = Path(__file__).resolve().parents[1]
PRI2_FIXTURES = ROOT / "tests/fixtures/podcast_research"
PRI3_FIXTURES = PRI2_FIXTURES / "pri3"
PRI3_REGISTRY = PRI3_FIXTURES / "registry.json"
PRI3_TRANSPORT = PRI3_FIXTURES / "transport.json"
SOURCES_FIXTURE = PRI2_FIXTURES / "sources.json"
NAKED_HASHES = PRI2_FIXTURES / "naked_bible_artifact_hashes.json"


def fixed_clock() -> datetime:
    return datetime(2026, 2, 1, 12, 30, 0, tzinfo=timezone.utc)


def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


def pri3_source() -> dict[str, Any]:
    registry = json.loads(PRI3_REGISTRY.read_text(encoding="utf-8"))
    source = find_source(registry, "pri3-teaching")
    assert source is not None
    return copy.deepcopy(source)


def fixture_source(source_id: str) -> dict[str, Any]:
    registry = json.loads(SOURCES_FIXTURE.read_text(encoding="utf-8"))
    source = find_source(registry, source_id)
    assert source is not None
    return copy.deepcopy(source)


def transport_specs() -> dict[str, Any]:
    payload = json.loads(PRI3_TRANSPORT.read_text(encoding="utf-8"))
    return copy.deepcopy(payload["responses"])


def make_transport(specs: dict[str, Any] | None = None) -> FixtureTransport:
    return FixtureTransport(specs or transport_specs(), base_dir=PRI3_FIXTURES)


def make_fetcher(
    transport: Any | None = None,
    *,
    max_retries: int = 2,
    sleep_calls: list[float] | None = None,
    clock: Any = fixed_clock,
) -> SafeFetcher:
    if transport is None:
        transport = make_transport()
    calls = sleep_calls if sleep_calls is not None else []

    def sleeper(seconds: float) -> None:
        calls.append(seconds)

    return SafeFetcher(
        transport=transport,
        resolver=public_resolver,
        clock=clock,
        max_retries=max_retries,
        sleep=sleeper,
    )


def run_full(
    tmp_path: Path,
    *,
    source: dict[str, Any] | None = None,
    transport: Any | None = None,
    limit: int = 20,
    fetcher: SafeFetcher | None = None,
) -> tuple[StateStore, SafeFetcher, dict[str, dict[str, Any]]]:
    source = source or pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = fetcher or make_fetcher(transport)
    results = {
        "discovery": run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=limit),
        "verification": run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=limit),
        "acquisition": run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=limit),
        "normalization": run_normalization(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=limit),
    }
    return store, fetcher, results


def snapshot_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snapshot[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


class InterruptingTransport(FixtureTransport):
    def __init__(
        self,
        responses: dict[str, Any],
        *,
        base_dir: Path,
        interrupt_substring: str,
        interrupt_on_call: int,
    ) -> None:
        super().__init__(responses, base_dir=base_dir)
        self.interrupt_substring = interrupt_substring
        self.interrupt_on_call = interrupt_on_call
        self._matching_calls = 0

    def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
        if self.interrupt_substring in url:
            self._matching_calls += 1
            if self._matching_calls == self.interrupt_on_call:
                raise KeyboardInterrupt("simulated interruption")
        return super().__call__(url, timeout, max_bytes)


# ---------------------------------------------------------------------------
# Security and input rejection


def test_url_validation_enforces_https_allowlist_and_navigation_safety():
    hosts = ["teaching.example.invalid"]
    assert validate_url("https://teaching.example.invalid/episodes/0001", hosts)
    unsafe_urls = [
        "http://teaching.example.invalid/episodes/0001",
        "https://evil.example/episodes/0001",
        "https://user:pass@teaching.example.invalid/episodes/0001",
        "https://teaching.example.invalid:8443/episodes/0001",
        "https://teaching.example.invalid/episodes/../secret",
        "https://teaching.example.invalid/episodes/%2e%2e/secret",
        "https://teaching.example.invalid/episodes\\secret",
        "https://127.0.0.1/episodes/0001",
        "https://[::1]/episodes/0001",
        "https://localhost/episodes/0001",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ]
    for url in unsafe_urls:
        with pytest.raises(SecurityError):
            validate_url(url, hosts)


def test_safe_fetcher_rejects_private_dns_and_unsafe_redirects():
    calls: list[str] = []

    class RecordingTransport:
        def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
            calls.append(url)
            return TransportResponse(200, {"Content-Type": "text/plain"}, b"ok")

    fetcher = SafeFetcher(
        transport=RecordingTransport(),
        resolver=lambda host: ["10.0.0.5"],
        clock=fixed_clock,
        sleep=lambda seconds: None,
    )
    with pytest.raises(FetchError) as excinfo:
        fetcher.fetch("https://teaching.example.invalid/a", allowed_hosts=["teaching.example.invalid"])
    assert excinfo.value.code == "URL_PRIVATE_NETWORK"
    assert calls == []

    redirect_calls: list[str] = []

    class RedirectTransport:
        def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
            redirect_calls.append(url)
            if url.endswith("/start"):
                return TransportResponse(302, {"Location": "https://evil.example/secret"}, b"")
            return TransportResponse(200, {"Content-Type": "text/plain"}, b"ok")

    redirect_fetcher = SafeFetcher(
        transport=RedirectTransport(),
        resolver=public_resolver,
        clock=fixed_clock,
        sleep=lambda seconds: None,
    )
    with pytest.raises(FetchError) as redirect_error:
        redirect_fetcher.fetch(
            "https://teaching.example.invalid/start",
            allowed_hosts=["teaching.example.invalid"],
        )
    assert redirect_error.value.code == "URL_HOST_NOT_ALLOWED"
    assert redirect_error.value.kind == "unsafe"
    assert redirect_calls == ["https://teaching.example.invalid/start"]


def test_safe_fetcher_follows_valid_redirect_and_records_provenance():
    class RedirectTransport:
        def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
            if url.endswith("/start"):
                return TransportResponse(301, {"Location": "/final"}, b"")
            return TransportResponse(200, {"Content-Type": "text/plain"}, b"final-bytes")

    fetcher = SafeFetcher(
        transport=RedirectTransport(),
        resolver=public_resolver,
        clock=fixed_clock,
        sleep=lambda seconds: None,
    )
    result = fetcher.fetch("https://teaching.example.invalid/start", allowed_hosts=["teaching.example.invalid"])
    assert result.final_url == "https://teaching.example.invalid/final"
    assert result.redirects == ("https://teaching.example.invalid/final",)
    assert result.body == b"final-bytes"
    assert result.retrieval_time == "2026-02-01T12:30:00Z"


def test_safe_fetcher_rejects_redirect_to_private_or_http_destination():
    for location, expected_code in (
        ("https://127.0.0.1/private", "URL_PRIVATE_NETWORK"),
        ("http://teaching.example.invalid/plain", "URL_NOT_HTTPS"),
        ("https://teaching.example.invalid/../escape", "URL_PATH_UNSAFE"),
    ):
        class RedirectTransport:
            def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
                return TransportResponse(302, {"Location": location}, b"")

        fetcher = SafeFetcher(
            transport=RedirectTransport(),
            resolver=public_resolver,
            clock=fixed_clock,
            sleep=lambda seconds: None,
        )
        with pytest.raises(FetchError) as excinfo:
            fetcher.fetch("https://teaching.example.invalid/start", allowed_hosts=["teaching.example.invalid"])
        assert excinfo.value.code == expected_code


def test_safe_parse_xml_rejects_doctype_entities_and_malformed_xml():
    valid = b"<rss version='2.0'><channel><item><title>ok</title></item></channel></rss>"
    assert parse_xml_safely(valid).tag == "rss"
    unsafe_documents = [
        b"<!DOCTYPE rss [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]><rss><channel/></rss>",
        b"<!DOCTYPE rss [<!ENTITY a 'b'>]><rss><channel/></rss>",
        b"<rss><channel><item></rss>",
        b"<rss>" + b"<a>" * 80 + b"</a>" * 80 + b"</rss>",
        b"",
    ]
    for document in unsafe_documents:
        with pytest.raises(SecurityError) as excinfo:
            parse_xml_safely(document)
        assert excinfo.value.code == "XML_UNSAFE"
    with pytest.raises(SecurityError) as size_error:
        parse_xml_safely(valid, max_bytes=10)
    assert size_error.value.code == "FETCH_RESPONSE_TOO_LARGE"


def test_safe_fetcher_enforces_size_limits_and_content_type():
    class BigTransport:
        def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
            return TransportResponse(200, {"Content-Type": "text/plain"}, b"x" * (max_bytes + 1))

    fetcher = SafeFetcher(
        transport=BigTransport(),
        resolver=public_resolver,
        clock=fixed_clock,
        max_bytes=20,
        max_retries=3,
        sleep=lambda seconds: None,
    )
    with pytest.raises(FetchError) as excinfo:
        fetcher.fetch(
            "https://teaching.example.invalid/transcripts/0001.txt",
            allowed_hosts=["teaching.example.invalid"],
            allowed_content_types=["text/plain"],
        )
    assert excinfo.value.code == "FETCH_RESPONSE_TOO_LARGE"
    assert fetcher.call_count == 1

    class WrongTypeTransport:
        def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
            return TransportResponse(200, {"Content-Type": "image/png"}, b"fake")

    type_fetcher = SafeFetcher(
        transport=WrongTypeTransport(),
        resolver=public_resolver,
        clock=fixed_clock,
        max_retries=3,
        sleep=lambda seconds: None,
    )
    with pytest.raises(FetchError) as type_error:
        type_fetcher.fetch(
            "https://teaching.example.invalid/transcripts/0001.png",
            allowed_hosts=["teaching.example.invalid"],
            allowed_content_types=["text/plain"],
        )
    assert type_error.value.code == "FETCH_UNSUPPORTED_CONTENT"
    assert type_fetcher.call_count == 1


def test_fixture_transport_rejects_body_file_traversal(tmp_path):
    fixture = tmp_path / "transport.json"
    fixture.write_text(
        json.dumps({"responses": {"https://teaching.example.invalid/x": {"status": 200, "body_file": "../secret"}}}),
        encoding="utf-8",
    )
    transport = FixtureTransport.from_file(fixture)
    fetcher = SafeFetcher(
        transport=transport,
        resolver=public_resolver,
        clock=fixed_clock,
        sleep=lambda seconds: None,
    )
    with pytest.raises(SecurityError) as excinfo:
        fetcher.fetch("https://teaching.example.invalid/x", allowed_hosts=["teaching.example.invalid"])
    assert excinfo.value.code == "FIXTURE_PATH_UNSAFE"


def test_state_root_rejects_tracked_paths_and_path_traversal(tmp_path):
    default_root = resolve_state_root(None)
    assert default_root == (ROOT / ".bhf-data" / "podcast-research").resolve()
    assert resolve_state_root(tmp_path / "private-state") == (tmp_path / "private-state").resolve()
    with pytest.raises(SecurityError) as tracked_error:
        resolve_state_root(ROOT / "docs" / "podcast-state")
    assert tracked_error.value.code == "STATE_PATH_UNSAFE"
    with pytest.raises(SecurityError):
        resolve_state_root(ROOT / ".bhf-data" / ".." / "framework")
    with pytest.raises(SecurityError):
        safe_join(tmp_path, "..", "escape")
    with pytest.raises(SecurityError):
        resolve_relative_file(tmp_path, "../escape")

    store = StateStore(tmp_path / "state", dry_run=True)
    with pytest.raises(RuntimeError):
        store.write_checkpoint({
            "source_id": "pri3-teaching",
            "stage": "discovery",
            "episode_id": "pri3-teaching:ep-1",
            "revision": 1,
        })


def test_private_state_is_ignored_and_excluded_from_deployment_packages():
    ignored_paths = [
        ".bhf-data/podcast-research/cache/example/blob.bin",
        ".bhf-data/podcast-research/normalized/example/doc.json",
        ".bhf-benchmark-evidence/pri3/evidence.json",
    ]
    for path in ignored_paths:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path],
            cwd=ROOT,
            check=False,
        )
        assert result.returncode == 0, path

    vercel = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    include_files = vercel["functions"]["bhf_web/app.py"]["includeFiles"]
    for forbidden in (".bhf-data", "podcast-research", "research/podcasts", "/cache/", "/normalized/"):
        assert forbidden not in include_files
    assert vercel["functions"]["bhf_web/app.py"]["excludeFiles"].find(".bhf-data/**") >= 0

    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    for forbidden in (".bhf-data", "podcast-research", "research/podcasts", "transcript"):
        assert forbidden not in manifest

    vercelignore = (ROOT / ".vercelignore").read_text(encoding="utf-8")
    for expected in (".bhf-data/**", ".bhf-benchmark-evidence/**", "tools/**", "tests/**", "docs/**"):
        assert expected in vercelignore

    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    forbidden_tracked = [
        path
        for path in tracked
        if "podcast-research" in path
        or path.startswith(".bhf-data/pri3/")
        or path.startswith(".bhf-data/podcast-research/")
        or path.startswith(".bhf-benchmark-evidence/")
        or (path.endswith((".bin", ".vtt", ".srt")) and "tests/fixtures/podcast_research" not in path)
    ]
    assert forbidden_tracked == []


# ---------------------------------------------------------------------------
# Discovery


def test_rss_and_html_discovery_merge_deduplicates_and_rejects_unsafe_links():
    source = pri3_source()
    feed = (PRI3_FIXTURES / "feed.xml").read_bytes()
    archive = (PRI3_FIXTURES / "archive.html").read_bytes()
    feed_candidates, feed_rejected = parse_feed(feed, source=source, feed_url=source["podcast"]["rss_feed_url"])
    html_candidates, html_rejected = parse_html_archive(
        archive,
        base_url=source["podcast"]["official_website"],
        official_hosts=source["official_hosts"],
    )
    assert len(feed_candidates) == 3
    assert feed_rejected == []
    assert feed_candidates[0]["title"] == "Synthetic Teaching Episode"
    assert feed_candidates[0]["publication_date"] == "2026-01-15"
    assert feed_candidates[0]["duration_seconds"] == 3600
    assert feed_candidates[0]["duration_text"] == "60:00"
    assert feed_candidates[0]["transcript_url"].endswith("/transcripts/0001.pdf")
    assert len(html_candidates) == 3
    rejected_codes = {item["code"] for item in html_rejected}
    assert rejected_codes == {"URL_NOT_HTTPS", "URL_HOST_NOT_ALLOWED"}

    adapter = get_adapter(source)
    assert isinstance(adapter, GenericRssHtmlAdapter)
    transport = make_transport()
    fetcher = make_fetcher(transport)
    discovery = adapter.discover(source, fetcher)
    assert len(discovery.episodes) == 3
    assert len({candidate["episode_url"] for candidate in discovery.episodes}) == 3
    assert discovery.fetched_urls == [
        "https://teaching.example.invalid/feed.xml",
        "https://teaching.example.invalid/",
    ]
    assert len(discovery.rejected) == 2


def test_repeat_discovery_of_unchanged_episodes_produces_no_duplicates(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    first = run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert first["status"] == "ok"
    assert first["processed_count"] == 3
    assert first["rejected_count"] == 2
    episode_ids = {item["episode_id"] for item in first["results"]}
    assert len(episode_ids) == 3

    second = run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert second["status"] == "ok"
    assert second["processed_count"] == 0
    assert second["skipped_count"] == 3
    assert second["writes"] == 0
    checkpoints = store.list_checkpoint_records("pri3-teaching", "discovery")
    assert len(checkpoints) == 3
    assert {checkpoint["episode_id"] for checkpoint in checkpoints} == episode_ids
    assert all(checkpoint["revision"] == 1 for checkpoint in checkpoints)


def test_changed_metadata_retains_stable_episode_id_and_creates_new_revision(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    first = run_discovery(source, store=store, fetcher=make_fetcher(), clock=fixed_clock, limit=20)
    episode_ids = sorted(item["episode_id"] for item in first["results"])
    assert len(episode_ids) == 3

    specs = transport_specs()
    feed_path = PRI3_FIXTURES / "feed.xml"
    original_feed = feed_path.read_text(encoding="utf-8")
    specs["https://teaching.example.invalid/feed.xml"] = {
        "status": 200,
        "headers": {"Content-Type": "application/rss+xml; charset=utf-8"},
        "body": original_feed.replace(
            "<title>Synthetic Teaching Episode Two</title>",
            "<title>Synthetic Teaching Episode Two Revised</title>",
        ),
    }
    second = run_discovery(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert second["processed_count"] == 1
    assert second["skipped_count"] == 2
    changed_result = second["results"][0]
    changed_id = changed_result["episode_id"]
    assert changed_id in episode_ids
    assert changed_result["revision"] == 2

    latest = store.latest_checkpoint("pri3-teaching", "discovery", changed_id)
    assert latest is not None
    assert latest["revision"] == 2
    assert latest["output"]["title"] == "Synthetic Teaching Episode Two Revised"
    history = store.list_checkpoint_records("pri3-teaching", "discovery", changed_id)
    assert [record["revision"] for record in history] == [1, 2]
    assert history[0]["output"]["title"] == "Synthetic Teaching Episode Two"

    third = run_discovery(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert third["processed_count"] == 0
    assert third["skipped_count"] == 3
    assert len(store.list_checkpoint_records("pri3-teaching", "discovery", changed_id)) == 2


def test_discovery_security_parse_failures_and_unsafe_feed_urls(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    specs = transport_specs()
    specs["https://teaching.example.invalid/feed.xml"] = {
        "status": 200,
        "headers": {"Content-Type": "application/rss+xml"},
        "body": "<!DOCTYPE rss [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]><rss><channel/></rss>",
    }
    summary = run_discovery(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert summary["status"] == "error"
    assert summary["errors"][0]["code"] == "XML_UNSAFE"
    assert store.list_checkpoint_records("pri3-teaching") == []
    assert store.load_run_state("pri3-teaching")["status"] == "error"

    specs = transport_specs()
    specs["https://teaching.example.invalid/feed.xml"] = {
        "status": 200,
        "headers": {"Content-Type": "application/rss+xml"},
        "body": "<rss><channel><item></rss>",
    }
    malformed = run_discovery(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert malformed["status"] == "error"
    assert malformed["errors"][0]["code"] == "XML_UNSAFE"

    bad_source = copy.deepcopy(source)
    bad_source["podcast"]["rss_feed_url"] = "https://evil.example/feed.xml"
    bad_store = StateStore(tmp_path / "state-bad")
    bad = run_discovery(
        bad_source,
        store=bad_store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert bad["status"] == "error"
    assert bad["errors"][0]["code"] == "URL_HOST_NOT_ALLOWED"


def test_naked_bible_adapter_remains_read_only():
    registry = json.loads((ROOT / "framework/research/podcasts/sources.json").read_text(encoding="utf-8"))
    source = find_source(registry, "naked-bible-podcast")
    assert source is not None
    adapter = get_adapter(source)
    assert isinstance(adapter, NakedBibleReadOnlyAdapter)
    discovery = adapter.discover(source, None)
    assert len(discovery.episodes) == 479
    assert all(str(candidate["existing_episode"]["episode_id"]).startswith("nbp-") for candidate in discovery.episodes)
    assert discovery.fetched_urls == []
    assert parse_episode_html((PRI3_FIXTURES / "episode-0001.html").read_bytes())["title"] == "Synthetic Teaching Episode"


# ---------------------------------------------------------------------------
# Metadata verification


def test_metadata_verification_marks_verified_and_does_not_infer_speakers(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    discovered = run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert discovered["processed_count"] == 3
    verification = run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert verification["status"] == "ok"
    assert verification["processed_count"] == 3
    assert verification["network_requests"] == 3
    assert all(item["metadata_verification_status"] == "verified" for item in verification["results"])
    checkpoints = store.all_latest_checkpoints("pri3-teaching", "verification")
    for checkpoint in checkpoints.values():
        episode = checkpoint["output"]
        assert episode["metadata_verification_status"] == "verified"
        assert episode["verified_at"] == "2026-02-01"
        assert episode["verification_sources"] == [episode["episode_url"]]
        assert episode["speakers"] == []
        assert episode["transcript"]["availability"] == "linked_unchecked"
        assert validate_episode(episode, source=source) == []

    second = run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert second["processed_count"] == 0
    assert second["skipped_count"] == 3
    assert second["network_requests"] == 0
    assert second["writes"] == 0


def test_metadata_verification_conflict_marks_partially_verified(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    specs = transport_specs()
    specs["https://teaching.example.invalid/episodes/0001"] = {
        "status": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": (
            (PRI3_FIXTURES / "episode-0001.html")
            .read_text(encoding="utf-8")
            .replace("Synthetic Teaching Episode", "Different Page Title")
            .replace("2026-01-15", "2026-02-15")
        ),
    }
    result = run_verification(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert result["status"] == "ok"
    assert result["processed_count"] == 3
    by_episode = {item["episode_id"]: item for item in result["results"]}
    # The first episode is the existing registry episode example-teaching:ep-0001? No:
    # pri3 fixture has empty episode list, so episode 0001 is the first discovered ID.
    conflict_results = [item for item in result["results"] if item.get("conflicts")]
    assert len(conflict_results) == 1
    assert conflict_results[0]["metadata_verification_status"] == "partially_verified"
    conflict_fields = {conflict["field"] for conflict in conflict_results[0]["conflicts"]}
    assert conflict_fields == {"title", "publication_date"}
    assert result["failed_count"] == 0
    assert len(by_episode) == 3


def test_metadata_verification_parse_failure_checkpointed_and_retried(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    episodes = store.all_latest_checkpoints("pri3-teaching", "discovery")
    target_url = sorted(
        (record["output"]["episode_url"] for record in episodes.values())
    )[1]
    specs = transport_specs()
    specs[target_url] = {
        "status": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": b"\xff\xfe\x00malformed-html",
    }
    failing = run_verification(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert failing["status"] == "error"
    assert failing["failed_count"] == 1
    assert failing["processed_count"] == 2
    failed_results = [item for item in failing["results"] if item["status"] == "failed"]
    assert len(failed_results) == 1
    assert failed_results[0]["error"]["code"] == "TRANSCRIPT_MALFORMED" or failed_results[0]["error"]["code"] == "FETCH_PARSE_ERROR"
    retried = run_verification(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert retried["processed_count"] == 1
    assert retried["skipped_count"] == 2
    assert retried["failed_count"] == 0


# ---------------------------------------------------------------------------
# Authorization, acquisition, retries, and cache provenance


def test_missing_acquisition_authorization_makes_zero_requests_and_records_reason(tmp_path):
    source = fixture_source("example-podcast")
    assert source["rights"]["acquisition"]["status"] == "unknown"
    store = StateStore(tmp_path / "state")
    transport = make_transport()
    fetcher = make_fetcher(transport)
    summary = run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert summary["status"] == "blocked"
    assert summary["network_requests"] == 0
    assert transport.calls == []
    assert summary["blocked_reason"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert summary["blocked_reason"]["details"]["rights_dimension"] == "acquisition"
    assert summary["blocked_count"] == 1
    checkpoint = store.latest_checkpoint("example-podcast", "acquisition", "example-podcast:ep-0001")
    assert checkpoint is not None
    assert checkpoint["status"] == "blocked"
    assert checkpoint["error"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert checkpoint["output"] is None
    assert store.load_cache_manifest("example-podcast")["entries"] == []
    assert store.list_checkpoint_records("example-podcast", "acquisition")


def test_acquisition_authorization_with_no_episodes_still_records_blocked_reason(tmp_path):
    source = pri3_source()
    source["rights"]["acquisition"]["status"] = "unknown"
    source["rights"]["acquisition"]["evidence_ref"] = None
    source["rights"]["acquisition"]["decided_at"] = None
    store = StateStore(tmp_path / "state")
    transport = make_transport()
    summary = run_acquisition(source, store=store, fetcher=make_fetcher(transport), clock=fixed_clock, limit=20)
    assert summary["status"] == "blocked"
    assert summary["blocked_reason"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert transport.calls == []
    run_state = store.load_run_state("pri3-teaching")
    assert run_state["status"] == "blocked"
    assert run_state["reason_code"] == "ACQUISITION_NOT_AUTHORIZED"


def test_acquisition_stores_hashes_retrieval_provenance_and_rights_decision(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    before_calls = fetcher.call_count
    acquisition = run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert acquisition["status"] == "ok"
    assert acquisition["processed_count"] == 3
    assert acquisition["network_requests"] == 3
    assert fetcher.call_count - before_calls == 3
    manifest = store.load_cache_manifest("pri3-teaching")
    assert len(manifest["entries"]) == 3
    for entry in manifest["entries"]:
        assert entry["origin_url"].startswith("https://teaching.example.invalid/")
        assert entry["final_url"] == entry["origin_url"]
        assert entry["requested_url"] == entry["origin_url"]
        assert entry["retrieval_time"] == "2026-02-01T12:30:00Z"
        assert entry["http_status"] == 200
        assert entry["content_type"] == "text/plain"
        assert entry["byte_size"] > 0
        assert len(entry["checksum_sha256"]) == 64
        assert entry["cache_relpath"] == f"cache/pri3-teaching/blobs/{entry['checksum_sha256']}.bin"
        assert not entry["cache_relpath"].startswith("/")
        assert entry["rights_decision_reference"]["dimension"] == "acquisition"
        assert entry["rights_decision_reference"]["status"] == "granted"
        assert entry["rights_decision_reference"]["evidence_ref"] == "synthetic-pri3-acquisition-grant-001"
        assert entry["retrieval_provenance"]["checksum_sha256"] == entry["checksum_sha256"]
        assert entry["retrieval_provenance"]["redirects"] == []
        blob = store.cache_blob_path("pri3-teaching", entry["checksum_sha256"])
        assert blob.is_file()
        assert hashlib.sha256(blob.read_bytes()).hexdigest() == entry["checksum_sha256"]
        assert "/Users/" not in json.dumps(entry) and "/home/" not in json.dumps(entry)
    checkpoint = store.latest_checkpoint("pri3-teaching", "acquisition", manifest["entries"][0]["episode_id"])
    assert checkpoint["output"]["transcript"]["availability"] == "accessible"
    assert checkpoint["details"]["checksum_sha256"] == manifest["entries"][0]["checksum_sha256"]
    assert checkpoint["details"]["rights_decision_reference"]["status"] == "granted"

    second = run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert second["processed_count"] == 0
    assert second["skipped_count"] == 3
    assert second["network_requests"] == 0
    assert second["writes"] == 0


def test_authorization_dimensions_are_independent(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    normal_fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)

    # Acquisition granted while processing is denied: acquisition still runs,
    # normalization is blocked by processing authorization.
    processing_denied = copy.deepcopy(source)
    processing_denied["rights"]["processing"].update({
        "status": "denied",
        "evidence_ref": "synthetic-processing-denied-001",
        "decided_at": "2026-02-01",
        "decided_by": "Synthetic Reviewer",
    })
    acq_transport = make_transport()
    acquisition = run_acquisition(
        processing_denied,
        store=store,
        fetcher=make_fetcher(acq_transport),
        clock=fixed_clock,
        limit=20,
    )
    assert acquisition["status"] == "ok"
    assert len(acq_transport.calls) == 3
    normalization_blocked = run_normalization(
        processing_denied,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert normalization_blocked["status"] == "blocked"
    assert normalization_blocked["blocked_reason"]["code"] == "PROCESSING_NOT_AUTHORIZED"
    assert normalization_blocked["blocked_count"] == 3
    assert normalization_blocked["processed_count"] == 0
    assert not store.list_normalized_documents("pri3-teaching")

    # Acquisition denied while processing is granted: zero acquisition requests;
    # normalization still requires an authorized acquisition checkpoint.
    acquisition_denied = copy.deepcopy(source)
    acquisition_denied["rights"]["acquisition"].update({
        "status": "denied",
        "evidence_ref": "synthetic-acquisition-denied-001",
        "decided_at": "2026-02-01",
        "decided_by": "Synthetic Reviewer",
    })
    denied_transport = make_transport()
    fresh_store = StateStore(tmp_path / "state-denied")
    run_discovery(acquisition_denied, store=fresh_store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    denied = run_acquisition(
        acquisition_denied,
        store=fresh_store,
        fetcher=make_fetcher(denied_transport),
        clock=fixed_clock,
        limit=20,
    )
    assert denied["status"] == "blocked"
    assert denied["blocked_reason"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert denied_transport.calls == []
    assert denied["network_requests"] == 0
    missing_acquisition = run_normalization(
        acquisition_denied,
        store=fresh_store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert missing_acquisition["status"] == "blocked"
    assert missing_acquisition["processed_count"] == 0

    # Quotation and publication decisions do not authorize or block ingestion.
    unrelated_changed = copy.deepcopy(source)
    unrelated_changed["rights"]["quotation"]["status"] = "unknown"
    unrelated_changed["rights"]["publication"]["status"] = "denied"
    unrelated_changed["rights"]["publication"]["evidence_ref"] = "synthetic-publication-denied-001"
    unrelated_changed["rights"]["publication"]["decided_at"] = "2026-02-01"
    unrelated_changed["rights"]["publication"]["decided_by"] = "Synthetic Reviewer"
    rerun_acquisition = run_acquisition(
        unrelated_changed,
        store=store,
        fetcher=make_fetcher(make_transport()),
        clock=fixed_clock,
        limit=20,
    )
    assert rerun_acquisition["processed_count"] == 0
    assert rerun_acquisition["skipped_count"] == 3
    normalized = run_normalization(
        unrelated_changed,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert normalized["processed_count"] == 3
    assert normalized["status"] == "ok"


def test_transient_failure_retries_bounded_then_succeeds(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    transcript_urls = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )
    target = transcript_urls[0]
    specs = transport_specs()
    ok_spec = specs[target]
    specs[target] = [
        {"status": 500, "headers": {"Content-Type": "text/plain"}, "body_file": ok_spec["body_file"]},
        {"status": 502, "headers": {"Content-Type": "text/plain"}, "body_file": ok_spec["body_file"]},
        ok_spec,
    ]
    sleep_calls: list[float] = []
    transport = make_transport(specs)
    summary = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(transport, max_retries=2, sleep_calls=sleep_calls),
        clock=fixed_clock,
        limit=20,
    )
    assert summary["status"] == "ok"
    assert summary["processed_count"] == 3
    assert len(sleep_calls) == 2
    assert transport.calls.count(target) == 3
    for delay in sleep_calls:
        assert 0 < delay <= 1.0


def test_transient_failure_exhausts_bounded_retries(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    target = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )[0]
    specs = transport_specs()
    specs[target] = {"status": 503, "headers": {"Content-Type": "text/plain"}, "body": b"unavailable"}
    transport = make_transport(specs)
    sleep_calls: list[float] = []
    summary = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(transport, max_retries=2, sleep_calls=sleep_calls),
        clock=fixed_clock,
        limit=20,
    )
    assert summary["status"] == "error"
    assert summary["failed_count"] == 1
    assert transport.calls.count(target) == 3  # initial attempt plus two bounded retries
    assert len(sleep_calls) == 2
    failed_results = [item for item in summary["results"] if item["status"] == "failed"]
    assert failed_results[0]["error"]["code"] == "FETCH_TRANSIENT_ERROR"


def test_permanent_http_failure_is_not_retried_and_retry_resumes_only_failed(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    target = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )[0]
    specs = transport_specs()
    specs[target] = {"status": 404, "headers": {"Content-Type": "text/plain"}, "body": b"not found"}
    transport = make_transport(specs)
    summary = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(transport, max_retries=3),
        clock=fixed_clock,
        limit=20,
    )
    assert summary["status"] == "error"
    assert summary["failed_count"] == 1
    assert transport.calls.count(target) == 1
    failed_id = [item["episode_id"] for item in summary["results"] if item["status"] == "failed"][0]
    failed_checkpoint = store.latest_checkpoint("pri3-teaching", "acquisition", failed_id)
    assert failed_checkpoint["status"] == "failed"
    assert failed_checkpoint["error"]["code"] == "FETCH_HTTP_ERROR"
    assert failed_checkpoint["error"]["status"] == 404

    retried = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert retried["status"] == "ok"
    assert retried["processed_count"] == 1
    assert retried["skipped_count"] == 2
    assert len(store.list_checkpoint_records("pri3-teaching", "acquisition", failed_id)) == 1
    retried_checkpoint = store.latest_checkpoint("pri3-teaching", "acquisition", failed_id)
    assert retried_checkpoint["status"] == "complete"
    assert len(retried_checkpoint["attempts"]) == 2


@pytest.mark.parametrize(
    ("status_code", "expected_code", "body"),
    [
        (401, "FETCH_AUTH_ERROR", b"unauthorized"),
        (429, "FETCH_USAGE_LIMIT", b"usage limit reached"),
    ],
)
def test_auth_and_usage_limit_pause_without_retry_and_resume_only_after_reset(
    tmp_path, status_code, expected_code, body
):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    transcript_urls = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )
    specs = transport_specs()
    for url in transcript_urls:
        specs[url] = {"status": status_code, "headers": {"Content-Type": "text/plain"}, "body": body}
    transport = make_transport(specs)
    sleep_calls: list[float] = []
    paused = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(transport, max_retries=3, sleep_calls=sleep_calls),
        clock=fixed_clock,
        limit=20,
    )
    assert paused["status"] == "paused"
    assert paused["paused"]["reason_code"] == expected_code
    assert paused["paused"]["resume_requires"] == "operator_reset"
    assert sleep_calls == []
    assert len(transport.calls) == 1  # auth/limit is not retried and the batch stops
    run_state = store.load_run_state("pri3-teaching")
    assert run_state["status"] == "paused"
    assert run_state["reason_code"] == expected_code

    still_paused_transport = make_transport()
    still_paused = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(still_paused_transport),
        clock=fixed_clock,
        limit=20,
    )
    assert still_paused["status"] == "paused"
    assert still_paused_transport.calls == []

    resumed = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
        reset_pause=True,
    )
    assert resumed["status"] == "ok"
    assert resumed["processed_count"] == 3
    assert store.load_run_state("pri3-teaching") is None
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 3


def test_missing_or_unsafe_transcript_reference_blocks_without_fetch(tmp_path):
    source = fixture_source("example-teaching")
    episode = load_source_episodes(source, base_dir=ROOT)[0]
    original_url = episode["transcript"]["official_url"]
    for mutation, expected_code in (
        (None, "NO_OFFICIAL_TRANSCRIPT_REFERENCE"),
        ("https://evil.example/transcript.pdf", "URL_HOST_NOT_ALLOWED"),
        ("http://teaching.example.invalid/transcript.pdf", "URL_NOT_HTTPS"),
    ):
        mutated_source = copy.deepcopy(source)
        mutated_episode = copy.deepcopy(episode)
        mutated_episode["transcript"]["official_url"] = mutation
        if mutation is None:
            mutated_episode["transcript"]["availability"] = "not_linked"
        mutated_episode["source_record_sha256"] = episode_fingerprint(mutated_episode)
        mutated_source["episodes"] = [mutated_episode]
        store = StateStore(tmp_path / f"state-{expected_code}")
        transport = make_transport()
        summary = run_acquisition(
            mutated_source,
            store=store,
            fetcher=make_fetcher(transport),
            clock=fixed_clock,
            limit=20,
        )
        assert summary["status"] == "blocked"
        assert summary["blocked_reason"]["code"] == expected_code
        assert summary["blocked_count"] == 1
        assert transport.calls == []
        assert summary["network_requests"] == 0
        assert store.load_cache_manifest(mutated_source["source_id"])["entries"] == []


def test_redirected_transcript_acquisition_records_redirect_and_validates_destination(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    target = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )[0]
    redirect_target = target.replace("/transcripts/", "/final-transcripts/")
    specs = transport_specs()
    ok_spec = specs[target]
    specs[target] = {"status": 302, "headers": {"Location": redirect_target}, "body": ""}
    specs[redirect_target] = ok_spec
    transport = make_transport(specs)
    summary = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(transport),
        clock=fixed_clock,
        limit=20,
    )
    assert summary["status"] == "ok"
    manifest = store.load_cache_manifest("pri3-teaching")
    redirected_entries = [entry for entry in manifest["entries"] if entry["requested_url"] == target]
    assert len(redirected_entries) == 1
    entry = redirected_entries[0]
    assert entry["final_url"] == redirect_target
    assert entry["redirects"] == [redirect_target]
    assert entry["origin_url"] == redirect_target

    bad_store = StateStore(tmp_path / "state-bad-redirect")
    run_discovery(source, store=bad_store, fetcher=make_fetcher(), clock=fixed_clock, limit=20)
    run_verification(source, store=bad_store, fetcher=make_fetcher(), clock=fixed_clock, limit=20)
    bad_specs = transport_specs()
    for url in (
        record["output"]["transcript"]["official_url"]
        for record in bad_store.all_latest_checkpoints("pri3-teaching", "verification").values()
    ):
        bad_specs[url] = {"status": 302, "headers": {"Location": "https://evil.example/steal"}, "body": ""}
    bad_transport = make_transport(bad_specs)
    bad = run_acquisition(
        source,
        store=bad_store,
        fetcher=make_fetcher(bad_transport),
        clock=fixed_clock,
        limit=20,
    )
    assert bad["status"] == "error"
    assert bad["failed_count"] == 3
    failed_error = [item for item in bad["results"] if item["status"] == "failed"][0]["error"]
    assert failed_error["code"] == "URL_HOST_NOT_ALLOWED"
    assert "https://evil.example/steal" not in bad_transport.calls
    assert bad_store.load_cache_manifest("pri3-teaching")["entries"] == []


def test_malformed_transcript_content_fails_normalization_without_writing_document(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    transcript_urls = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )
    specs = transport_specs()
    specs[transcript_urls[0]] = {
        "status": 200,
        "headers": {"Content-Type": "text/plain"},
        "body": b"\xff\xfe\x00malformed",
    }
    acquisition = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
    )
    assert acquisition["status"] == "ok"
    normalization = run_normalization(source, store=store, fetcher=make_fetcher(), clock=fixed_clock, limit=20)
    assert normalization["status"] == "error"
    assert normalization["failed_count"] == 1
    assert normalization["processed_count"] == 2
    failed = [item for item in normalization["results"] if item["status"] == "failed"][0]
    assert failed["error"]["code"] == "TRANSCRIPT_MALFORMED"
    assert len(store.list_normalized_documents("pri3-teaching")) == 2


# ---------------------------------------------------------------------------
# Normalization


def test_normalization_is_deterministic_and_preserves_form_feed_page_locators():
    source = pri3_source()
    episode = {
        "episode_id": "pri3-teaching:ep-pages",
        "duration_seconds": 3600,
        "transcript": {
            "availability": "accessible",
            "official_url": "https://teaching.example.invalid/transcripts/0001.pdf",
            "locator_types": ["page", "timestamp", "chunk", "paragraph"],
            "authorized_source_reference": None,
            "page_count": 3,
        },
    }
    data = (PRI3_FIXTURES / "transcript-pages.txt").read_bytes()
    first = normalize_transcript(
        data,
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-pages",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
        content_type="text/plain",
        parser_version=NORMALIZATION_VERSION,
        episode=episode,
        source=source,
    )
    second = normalize_transcript(
        data,
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-pages",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
        content_type="text/plain",
        parser_version=NORMALIZATION_VERSION,
        episode=episode,
        source=source,
    )
    assert first == second
    assert first["normalized_text_sha256"] == second["normalized_text_sha256"]
    assert first["normalized_document_sha256"] == second["normalized_document_sha256"]
    assert first["transcript_sha256"] == hashlib.sha256(data).hexdigest()
    assert first["page_count"] == 3
    assert first["locator_types"] == ["page", "chunk", "paragraph"]
    assert "timestamp" not in first["locator_types"]
    page_locators = [locator for locator in first["locators"] if locator["type"] == "page"]
    assert [locator["start_page"] for locator in page_locators] == [1, 2, 3]
    assert not [locator for locator in first["locators"] if locator["type"] == "timestamp"]
    assert all("excerpt" not in locator for locator in first["locators"])
    assert len(first["paragraphs"]) == 6
    assert len(first["chunks"]) >= 1
    for locator in first["locators"]:
        assert validate_locator(
            locator,
            source=source,
            episode=episode,
            page_count=first["page_count"],
        ) == []


def test_timed_and_plain_normalization_preserve_only_available_locators():
    source = pri3_source()
    timed_episode = {
        "episode_id": "pri3-teaching:ep-timed",
        "duration_seconds": 1800,
        "transcript": {
            "availability": "accessible",
            "official_url": "https://teaching.example.invalid/transcripts/0002.txt",
            "locator_types": ["page", "timestamp", "chunk", "paragraph"],
            "authorized_source_reference": None,
        },
    }
    timed = normalize_transcript(
        (PRI3_FIXTURES / "transcript-timed.txt").read_bytes(),
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-timed",
        source_origin_url="https://teaching.example.invalid/transcripts/0002.txt",
        content_type="text/plain",
        episode=timed_episode,
        source=source,
    )
    assert timed["page_count"] is None
    assert "timestamp" in timed["locator_types"]
    assert "page" not in timed["locator_types"]
    timestamp_locators = [locator for locator in timed["locators"] if locator["type"] == "timestamp"]
    assert [(locator["start"], locator.get("end")) for locator in timestamp_locators] == [
        ("00:00:00", "00:00:12"),
        ("00:00:12", "00:01:05"),
        ("00:01:05", None),
    ]
    assert not [locator for locator in timed["locators"] if locator["type"] == "page"]
    assert len(timed["segments"]) == 3
    for locator in timed["locators"]:
        assert validate_locator(locator, source=source, episode=timed_episode) == []

    plain_episode = {
        "episode_id": "pri3-teaching:ep-plain",
        "duration_seconds": 300,
        "transcript": {
            "availability": "accessible",
            "official_url": "https://teaching.example.invalid/transcripts/0003.txt",
            "locator_types": ["page", "timestamp", "chunk", "paragraph"],
            "authorized_source_reference": None,
        },
    }
    plain = normalize_transcript(
        (PRI3_FIXTURES / "transcript-plain.txt").read_bytes(),
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-plain",
        source_origin_url="https://teaching.example.invalid/transcripts/0003.txt",
        content_type="text/plain",
        episode=plain_episode,
        source=source,
    )
    assert plain["page_count"] is None
    assert plain["locator_types"] == ["chunk", "paragraph"]
    assert not [locator for locator in plain["locators"] if locator["type"] in {"page", "timestamp"}]
    assert plain["segments"] == []
    assert validate_locator(
        [locator for locator in plain["locators"] if locator["type"] == "paragraph"][0],
        source=source,
        episode=plain_episode,
    ) == []


def test_normalization_rejects_malformed_or_unsupported_content():
    source = pri3_source()
    episode = {
        "episode_id": "pri3-teaching:ep-bad",
        "duration_seconds": 300,
        "transcript": {
            "availability": "accessible",
            "official_url": "https://teaching.example.invalid/transcripts/0001.txt",
            "locator_types": ["paragraph", "chunk"],
            "authorized_source_reference": None,
        },
    }
    for data, content_type, expected in (
        (b"", "text/plain", "TRANSCRIPT_EMPTY"),
        (b"   \n\n", "text/plain", "TRANSCRIPT_EMPTY"),
        (b"\xff\xfe\x00bad", "text/plain", "TRANSCRIPT_MALFORMED"),
        (b"bad\x00bytes", "text/plain", "TRANSCRIPT_MALFORMED"),
        (b"%PDF-1.4 binary", "application/pdf", "TRANSCRIPT_UNSUPPORTED"),
    ):
        with pytest.raises(TranscriptError) as excinfo:
            normalize_transcript(
                data,
                source_id="pri3-teaching",
                episode_id="pri3-teaching:ep-bad",
                source_origin_url="https://teaching.example.invalid/transcripts/0001.txt",
                content_type=content_type,
                episode=episode,
                source=source,
            )
        assert excinfo.value.code == expected


def test_changed_source_content_creates_new_revisions_and_retains_history(tmp_path):
    source = pri3_source()
    store, fetcher, results = run_full(tmp_path)
    assert all(result["status"] == "ok" for result in results.values())
    episode_id = sorted(
        record["episode_id"]
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
    )[0]
    old_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    old_normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    old_doc = store.read_normalized(
        "pri3-teaching", episode_id, old_normalization["details"]["normalized_document_sha256"]
    )
    old_entry_checksum = old_acquisition["details"]["checksum_sha256"]

    transcript_url = old_acquisition["details"]["transcript_url"]
    specs = transport_specs()
    specs[transcript_url] = {
        "status": 200,
        "headers": {"Content-Type": "text/plain"},
        "body": "Changed synthetic transcript paragraph one.\n\nChanged synthetic paragraph two.\n",
    }
    forced = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
        force=True,
    )
    assert forced["processed_count"] == 1
    assert forced["skipped_count"] == 0
    new_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    assert new_acquisition["revision"] == 2
    assert new_acquisition["details"]["checksum_sha256"] != old_entry_checksum
    acquisition_history = store.list_checkpoint_records("pri3-teaching", "acquisition", episode_id)
    assert [record["revision"] for record in acquisition_history] == [1, 2]
    manifest = store.load_cache_manifest("pri3-teaching")
    entry_checksums = {entry["checksum_sha256"] for entry in manifest["entries"]}
    assert {old_entry_checksum, new_acquisition["details"]["checksum_sha256"]} <= entry_checksums
    assert store.cache_blob_path("pri3-teaching", old_entry_checksum).is_file()

    normalized = run_normalization(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert normalized["processed_count"] == 1
    assert normalized["skipped_count"] == 2
    new_normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    assert new_normalization["revision"] == 2
    assert new_normalization["details"]["normalized_document_sha256"] != old_doc["normalized_document_sha256"]
    normalization_history = store.list_checkpoint_records("pri3-teaching", "normalization", episode_id)
    assert [record["revision"] for record in normalization_history] == [1, 2]
    old_doc_path = store.normalized_path("pri3-teaching", episode_id, old_doc["normalized_document_sha256"])
    assert old_doc_path.is_file()
    assert len(store.list_normalized_documents("pri3-teaching")) == 4

    rerun = run_normalization(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
    assert rerun["processed_count"] == 0
    assert rerun["skipped_count"] == 3
    assert rerun["writes"] == 0


def test_full_pipeline_normalizes_three_locator_styles(tmp_path):
    store, _fetcher, results = run_full(tmp_path)
    assert {key: result["status"] for key, result in results.items()} == {
        "discovery": "ok",
        "verification": "ok",
        "acquisition": "ok",
        "normalization": "ok",
    }
    assert results["normalization"]["processed_count"] == 3
    assert results["normalization"]["writes"] == 3
    docs = [store.read_normalized(*(
        "pri3-teaching",
        record["episode_id"],
        record["details"]["normalized_document_sha256"],
    )) for record in store.all_latest_checkpoints("pri3-teaching", "normalization").values()]
    locator_sets = sorted(tuple(doc["locator_types"]) for doc in docs)
    assert locator_sets == [("chunk", "paragraph"), ("page", "chunk", "paragraph"), ("timestamp", "chunk", "paragraph")]
    assert all(doc["transcript_sha256"] == doc["locators"][0]["transcript_sha256"] for doc in docs)


# ---------------------------------------------------------------------------
# Bounded batches, interruption recovery, dry-run, and CLI


def test_bounded_batches_resume_without_duplicates(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    discovery_runs = [
        run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=1)
        for _ in range(3)
    ]
    assert [run["processed_count"] for run in discovery_runs] == [1, 1, 1]
    assert [run["has_more"] for run in discovery_runs] == [True, True, False]
    verification_runs = [
        run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=1)
        for _ in range(3)
    ]
    assert [run["processed_count"] for run in verification_runs] == [1, 1, 1]
    assert [run["has_more"] for run in verification_runs] == [True, True, False]
    acquisition_runs = [
        run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=1)
        for _ in range(3)
    ]
    assert [run["processed_count"] for run in acquisition_runs] == [1, 1, 1]
    assert [run["has_more"] for run in acquisition_runs] == [True, True, False]
    normalization_runs = [
        run_normalization(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=1)
        for _ in range(3)
    ]
    assert [run["processed_count"] for run in normalization_runs] == [1, 1, 1]
    assert [run["has_more"] for run in normalization_runs] == [True, True, False]
    for stage in ("discovery", "verification", "acquisition", "normalization"):
        records = store.list_checkpoint_records("pri3-teaching", stage)
        assert len(records) == 3
        assert len({record["episode_id"] for record in records}) == 3
        assert all(record["status"] == "complete" for record in records)
    final = run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=1)
    assert final["processed_count"] == 0
    assert final["skipped_count"] == 3


def test_interrupted_batch_resumes_completed_checkpoints_only(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    normal_fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)

    interrupting_transport = InterruptingTransport(
        transport_specs(),
        base_dir=PRI3_FIXTURES,
        interrupt_substring="/transcripts/",
        interrupt_on_call=3,
    )
    with pytest.raises(KeyboardInterrupt):
        run_acquisition(
            source,
            store=store,
            fetcher=make_fetcher(interrupting_transport),
            clock=fixed_clock,
            limit=20,
        )
    completed = store.all_latest_checkpoints("pri3-teaching", "acquisition")
    assert len(completed) == 2
    completed_ids = set(completed)
    assert len(store.list_checkpoint_records("pri3-teaching", "acquisition")) == 2

    resume_transport = make_transport()
    resumed = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(resume_transport),
        clock=fixed_clock,
        limit=20,
    )
    assert resumed["processed_count"] == 1
    assert resumed["skipped_count"] == 2
    assert len(resume_transport.calls) == 1
    for completed_id in completed_ids:
        assert len(store.list_checkpoint_records("pri3-teaching", "acquisition", completed_id)) == 1
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 3


def test_interruption_after_failed_fetch_preserves_completed_episode(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    normal_fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    transcript_urls = sorted(
        record["output"]["transcript"]["official_url"]
        for record in store.all_latest_checkpoints("pri3-teaching", "verification").values()
    )
    specs = transport_specs()
    for url in transcript_urls:
        specs[url] = {"status": 404, "headers": {"Content-Type": "text/plain"}, "body": b"not found"}
    transport = InterruptingTransport(
        specs,
        base_dir=PRI3_FIXTURES,
        interrupt_substring="/transcripts/",
        interrupt_on_call=2,
    )
    with pytest.raises(KeyboardInterrupt):
        run_acquisition(
            source,
            store=store,
            fetcher=make_fetcher(transport),
            clock=fixed_clock,
            limit=20,
        )
    records = store.list_checkpoint_records("pri3-teaching", "acquisition")
    failed = [record for record in records if record["status"] == "failed"]
    completed = [record for record in records if record["status"] == "complete"]
    assert len(failed) == 1
    assert len(completed) == 0
    resumed = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert resumed["processed_count"] == 3
    assert resumed["skipped_count"] == 0
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 3


def test_interruption_during_write_preserves_previous_checkpoint_and_recovers_temp(tmp_path, monkeypatch):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    normal_fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    episodes = sorted(store.all_latest_checkpoints("pri3-teaching", "verification"))
    first_id, second_id = episodes[0], episodes[1]
    first = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=1,
        only_episode=first_id,
    )
    assert first["processed_count"] == 1
    first_snapshot = store.latest_checkpoint("pri3-teaching", "acquisition", first_id)

    def fail_write(path: Path, payload: Any) -> None:
        # Simulate a mid-write failure on the second episode checkpoint only.
        if str(path).endswith("r0001.json"):
            raise OSError("simulated write interruption")
        original_atomic_write_json(path, payload)

    original_atomic_write_json = storage_module.atomic_write_json
    monkeypatch.setattr(storage_module, "atomic_write_json", fail_write)
    with pytest.raises(OSError):
        run_acquisition(
            source,
            store=store,
            fetcher=make_fetcher(),
            clock=fixed_clock,
            limit=1,
            only_episode=second_id,
        )
    monkeypatch.setattr(storage_module, "atomic_write_json", original_atomic_write_json)
    assert store.latest_checkpoint("pri3-teaching", "acquisition", first_id) == first_snapshot
    assert store.latest_checkpoint("pri3-teaching", "acquisition", second_id) is None

    stale_temp = store.root / "checkpoints" / "pri3-teaching" / "acquisition" / "leftover.json.tmp"
    stale_temp.parent.mkdir(parents=True, exist_ok=True)
    stale_temp.write_text("{partial", encoding="utf-8")
    dry_recovery = recover_state(store, dry_run=True)
    assert dry_recovery["temp_files_found"] == [stale_temp.relative_to(store.root).as_posix()]
    assert stale_temp.is_file()
    recovery = recover_state(store)
    assert recovery["temp_files_found"] == [stale_temp.relative_to(store.root).as_posix()]
    assert not stale_temp.exists()
    assert (store.root / "quarantine" / "temps" / "checkpoints" / "pri3-teaching" / "acquisition" / "leftover.json.tmp.partial").is_file()

    resumed = run_acquisition(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert resumed["processed_count"] == 2
    assert resumed["skipped_count"] == 1
    assert store.latest_checkpoint("pri3-teaching", "acquisition", first_id) == first_snapshot
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 3


def test_killed_batch_process_resumes_unfinished_episodes(tmp_path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    normal_fetcher = make_fetcher()
    run_discovery(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)
    run_verification(source, store=store, fetcher=normal_fetcher, clock=fixed_clock, limit=20)

    child_code = """
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from framework.research.podcasts.fetching import FixtureTransport, SafeFetcher
from framework.research.podcasts.pipeline import run_acquisition
from framework.research.podcasts.storage import StateStore
from framework.research.podcasts.validators import find_source

class KillTransport(FixtureTransport):
    def __init__(self, responses, *, base_dir):
        super().__init__(responses, base_dir=base_dir)
        self.transcript_calls = 0

    def __call__(self, url, timeout, max_bytes):
        if "/transcripts/" in url:
            self.transcript_calls += 1
            if self.transcript_calls == 3:
                os._exit(99)
        return super().__call__(url, timeout, max_bytes)

root = Path(sys.argv[1])
fixtures = Path(sys.argv[2])
state_root = Path(sys.argv[3])
registry = json.loads((fixtures / "pri3" / "registry.json").read_text(encoding="utf-8"))
source = find_source(registry, "pri3-teaching")
transport = KillTransport(
    json.loads((fixtures / "pri3" / "transport.json").read_text(encoding="utf-8"))["responses"],
    base_dir=fixtures / "pri3",
)
fetcher = SafeFetcher(
    transport=transport,
    resolver=lambda host: ["93.184.216.34"],
    clock=lambda: datetime(2026, 2, 1, 12, 30, 0, tzinfo=timezone.utc),
    sleep=lambda seconds: None,
)
run_acquisition(source, store=StateStore(state_root), fetcher=fetcher, clock=lambda: datetime(2026, 2, 1, 12, 30, 0, tzinfo=timezone.utc), limit=20)
"""
    completed = subprocess.run(
        [sys.executable, "-c", child_code, str(ROOT), str(PRI2_FIXTURES), str(store.root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 99, completed.stderr
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 2
    assert len(store.list_checkpoint_records("pri3-teaching", "acquisition")) == 2
    resumed = run_acquisition(source, store=store, fetcher=make_fetcher(), clock=fixed_clock, limit=20)
    assert resumed["processed_count"] == 1
    assert resumed["skipped_count"] == 2
    assert len(store.all_latest_checkpoints("pri3-teaching", "acquisition")) == 3


def test_dry_run_performs_zero_writes_and_zero_network_requests(tmp_path):
    source = pri3_source()
    store, _fetcher, _results = run_full(tmp_path)
    snapshot_before = snapshot_tree(store.root)

    counting_transport = make_transport()
    for stage_name, stage_fn in (
        ("discovery", run_discovery),
        ("verification", run_verification),
        ("acquisition", run_acquisition),
        ("normalization", run_normalization),
    ):
        fetcher = make_fetcher(counting_transport)
        summary = stage_fn(
            source,
            store=store,
            fetcher=fetcher,
            clock=fixed_clock,
            limit=20,
            dry_run=True,
        )
        assert summary["dry_run"] is True
        assert summary["writes"] == 0
        assert summary["network_requests"] == 0
        assert fetcher.call_count == 0
        assert counting_transport.calls == []
        assert snapshot_tree(store.root) == snapshot_before, stage_name

    fresh_root = tmp_path / "fresh-state"
    fresh_store = StateStore(fresh_root, dry_run=True)
    for stage_fn in (run_discovery, run_verification, run_acquisition, run_normalization):
        stage_fn(source, store=fresh_store, fetcher=make_fetcher(make_transport()), clock=fixed_clock, dry_run=True)
    assert not fresh_root.exists()

    unauthorized = fixture_source("example-podcast")
    blocked_transport = make_transport()
    blocked_dry = run_acquisition(
        unauthorized,
        store=StateStore(tmp_path / "blocked-state", dry_run=True),
        fetcher=make_fetcher(blocked_transport),
        clock=fixed_clock,
        dry_run=True,
    )
    assert blocked_dry["blocked_reason"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert blocked_transport.calls == []
    assert blocked_dry["writes"] == 0
    assert not (tmp_path / "blocked-state").exists()


def test_cli_stage_commands_status_dry_run_and_retry(tmp_path):
    state_dir = tmp_path / "cli-state"
    base_args = [
        "--registry", str(PRI3_REGISTRY),
        "--state-dir", str(state_dir),
        "--transport-fixture", str(PRI3_TRANSPORT),
        "--json",
    ]
    for command in ("discover", "verify-metadata", "acquire", "normalize"):
        completed = subprocess.run(
            [sys.executable, "tools/podcast_research.py", command, "--source", "pri3-teaching", *base_args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr + completed.stdout
        payload = json.loads(completed.stdout)
        assert payload["status"] == "ok", payload
    status = subprocess.run(
        [sys.executable, "tools/podcast_research.py", "status", "--source", "pri3-teaching", "--state-dir", str(state_dir), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    status_payload = json.loads(status.stdout)
    assert all(stage["statuses"].get("complete") == 3 for stage in status_payload["stages"].values())
    assert status_payload["cache"]["entry_count"] == 3
    assert status_payload["normalized_document_count"] == 3

    before = snapshot_tree(state_dir)
    dry = subprocess.run(
        [sys.executable, "tools/podcast_research.py", "normalize", "--source", "pri3-teaching", "--dry-run", *base_args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    dry_payload = json.loads(dry.stdout)
    assert dry_payload["dry_run"] is True
    assert dry_payload["writes"] == 0
    assert dry_payload["network_requests"] == 0
    assert snapshot_tree(state_dir) == before

    # Fresh dry-run discovery must not create the state directory.
    fresh_state = tmp_path / "fresh-cli-state"
    fresh = subprocess.run(
        [
            sys.executable,
            "tools/podcast_research.py",
            "discover",
            "--source",
            "pri3-teaching",
            "--registry",
            str(PRI3_REGISTRY),
            "--state-dir",
            str(fresh_state),
            "--transport-fixture",
            str(PRI3_TRANSPORT),
            "--dry-run",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(fresh.stdout)["dry_run"] is True
    assert not fresh_state.exists()

    # Missing acquisition authorization exits with blocked status and records a reason.
    unauthorized = subprocess.run(
        [
            sys.executable,
            "tools/podcast_research.py",
            "acquire",
            "--source",
            "example-podcast",
            "--registry",
            str(SOURCES_FIXTURE),
            "--state-dir",
            str(tmp_path / "unauthorized-state"),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert unauthorized.returncode == 2
    unauthorized_payload = json.loads(unauthorized.stdout)
    assert unauthorized_payload["status"] == "blocked"
    assert unauthorized_payload["blocked_reason"]["code"] == "ACQUISITION_NOT_AUTHORIZED"
    assert unauthorized_payload["network_requests"] == 0
    unauthorized_checkpoint = json.loads(
        next((tmp_path / "unauthorized-state").rglob("r0001.json")).read_text(encoding="utf-8")
    )
    assert unauthorized_checkpoint["status"] == "blocked"
    assert unauthorized_checkpoint["error"]["code"] == "ACQUISITION_NOT_AUTHORIZED"


def test_cli_retry_paused_requires_reset(tmp_path):
    state_dir = tmp_path / "retry-state"
    specs = transport_specs()
    for url in [url for url in specs if "/transcripts/" in url]:
        specs[url] = {"status": 429, "headers": {"Content-Type": "text/plain"}, "body": "limit"}
    paused_transport = tmp_path / "paused-transport.json"
    paused_transport.write_text(json.dumps({"responses": specs}), encoding="utf-8")
    # Copy fixture bodies into the temp transport directory so body_file paths resolve.
    for name in (
        "archive.html", "episode-0001.html", "episode-0002.html", "episode-0003.html",
        "feed.xml", "transcript-pages.txt", "transcript-plain.txt", "transcript-timed.txt",
    ):
        (tmp_path / name).write_bytes((PRI3_FIXTURES / name).read_bytes())
    for command in ("discover", "verify-metadata"):
        completed = subprocess.run(
            [
                sys.executable, "tools/podcast_research.py", command,
                "--source", "pri3-teaching",
                "--registry", str(PRI3_REGISTRY),
                "--state-dir", str(state_dir),
                "--transport-fixture", str(paused_transport),
                "--json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr + completed.stdout
    paused = subprocess.run(
        [
            sys.executable, "tools/podcast_research.py", "acquire",
            "--source", "pri3-teaching",
            "--registry", str(PRI3_REGISTRY),
            "--state-dir", str(state_dir),
            "--transport-fixture", str(paused_transport),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert paused.returncode == 2
    paused_payload = json.loads(paused.stdout)
    assert paused_payload["status"] == "paused"
    assert paused_payload["paused"]["reason_code"] == "FETCH_USAGE_LIMIT"

    paused_retry = subprocess.run(
        [
            sys.executable, "tools/podcast_research.py", "retry",
            "--stage", "acquisition",
            "--source", "pri3-teaching",
            "--registry", str(PRI3_REGISTRY),
            "--state-dir", str(state_dir),
            "--transport-fixture", str(PRI3_TRANSPORT),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert paused_retry.returncode == 2
    assert json.loads(paused_retry.stdout)["status"] == "paused"

    resumed = subprocess.run(
        [
            sys.executable, "tools/podcast_research.py", "retry",
            "--stage", "acquisition",
            "--reset-pause",
            "--source", "pri3-teaching",
            "--registry", str(PRI3_REGISTRY),
            "--state-dir", str(state_dir),
            "--transport-fixture", str(PRI3_TRANSPORT),
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert resumed.returncode == 0, resumed.stderr + resumed.stdout
    resumed_payload = json.loads(resumed.stdout)
    assert resumed_payload["status"] == "ok"
    assert resumed_payload["processed_count"] == 3


# ---------------------------------------------------------------------------
# Compatibility and fixture integrity


def test_naked_bible_archive_and_public_artifacts_are_byte_identical():
    hashes = json.loads(NAKED_HASHES.read_text(encoding="utf-8"))["artifacts"]
    for relative, expected in hashes.items():
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert actual == expected, relative


def test_pri3_fixture_registry_and_transport_are_valid():
    registry = json.loads(PRI3_REGISTRY.read_text(encoding="utf-8"))
    assert validate_registry(registry, base_dir=ROOT) == []
    source = find_source(registry, "pri3-teaching")
    assert source is not None
    assert source["transcript"]["locator_types"] == ["page", "timestamp", "chunk", "paragraph"]
    transport = make_transport()
    fetcher = make_fetcher(transport)
    discovery = get_adapter(source).discover(source, fetcher)
    assert len(discovery.episodes) == 3
    assert len(discovery.rejected) == 2


def test_no_production_runtime_module_imports_pri3_modules():
    forbidden = ("research.podcasts", "podcast_research")
    for directory in ("bhf_web", "bhf_agent"):
        for path in (ROOT / directory).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            for token in forbidden:
                assert token not in text, f"{path.relative_to(ROOT)} references {token}"
