"""PRI10A tests for raw PDF extraction and bounded same-URL refresh.

All fixtures are synthetic. No real transcript is acquired and all state is
written under temporary directories.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any
import zlib

import pytest

from framework.research.podcasts.fetching import FixtureTransport
from framework.research.podcasts.pipeline import (
    run_acquisition,
    run_discovery,
    run_normalization,
    run_refresh,
    run_verification,
)
from framework.research.podcasts.storage import StateStore
from framework.research.podcasts.transcript import (
    NORMALIZATION_VERSION,
    TranscriptError,
    normalize_transcript,
)
from framework.research.podcasts.validators import find_source
from tools.ckp5 import vercel_package
import framework.research.podcasts.transcript as transcript_module

ROOT = Path(__file__).resolve().parents[1]
PRI3_FIXTURES = ROOT / "tests/fixtures/podcast_research/pri3"
PRI3_REGISTRY = PRI3_FIXTURES / "registry.json"
PRI3_TRANSPORT = PRI3_FIXTURES / "transport.json"
PDF_URL = "https://teaching.example.invalid/transcripts/0001.pdf"


def fixed_clock():
    from datetime import datetime, timezone

    return datetime(2026, 2, 1, 12, 30, 0, tzinfo=timezone.utc)


def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


def pri3_source() -> dict[str, Any]:
    registry = json.loads(PRI3_REGISTRY.read_text(encoding="utf-8"))
    source = find_source(registry, "pri3-teaching")
    assert source is not None
    return copy.deepcopy(source)


def transport_specs() -> dict[str, Any]:
    payload = json.loads(PRI3_TRANSPORT.read_text(encoding="utf-8"))
    return copy.deepcopy(payload["responses"])


def make_transport(specs: dict[str, Any] | None = None) -> FixtureTransport:
    return FixtureTransport(specs or transport_specs(), base_dir=PRI3_FIXTURES)


def make_fetcher(transport: Any | None = None):
    from framework.research.podcasts.fetching import SafeFetcher

    return SafeFetcher(
        transport=transport or make_transport(),
        resolver=public_resolver,
        clock=fixed_clock,
        max_retries=2,
        sleep=lambda _seconds: None,
    )


def _escape_pdf_string(value: bytes) -> bytes:
    return value.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def make_pdf(
    pages: list[list[bytes]],
    *,
    compress: bool = False,
    encrypt: bool = False,
    filter_name: bytes | None = None,
) -> bytes:
    """Create a small synthetic PDF with one page per list and paragraphs per BT block."""

    objects: dict[int, bytes] = {}
    page_ids: list[tuple[int, int]] = []
    next_id = 4
    for _page in pages:
        page_ids.append((next_id, next_id + 1))
        next_id += 2
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = b" ".join(f"{page_id} 0 R".encode("ascii") for page_id, _ in page_ids)
    objects[2] = b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % len(page_ids)
    objects[3] = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )
    for (page_id, content_id), paragraphs in zip(page_ids, pages):
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        blocks = []
        for paragraph in paragraphs:
            blocks.append(
                b"BT /F1 12 Tf 72 720 Td ("
                + _escape_pdf_string(paragraph)
                + b") Tj ET"
            )
        stream = b"\n".join(blocks)
        if filter_name is not None:
            data = stream
            if filter_name == b"DCTDecode":
                data = b"\xff\xd8\xff\xe0 synthetic"
            objects[content_id] = (
                b"<< /Length %d /Filter /%s >>\nstream\n" % (len(data), filter_name)
                + data
                + b"\nendstream"
            )
        elif compress:
            compressed = zlib.compress(stream)
            objects[content_id] = (
                b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(compressed)
                + compressed
                + b"\nendstream"
            )
        else:
            objects[content_id] = (
                b"<< /Length %d >>\nstream\n" % len(stream)
                + stream
                + b"\nendstream"
            )
    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = len(output)
        output += f"{number} 0 obj\n".encode("ascii") + objects[number] + b"\nendobj\n"
    xref_offset = len(output)
    output += f"xref\n0 {max(objects) + 1}\n".encode("ascii")
    output += b"0000000000 65535 f \n"
    for number in range(1, max(objects) + 1):
        output += f"{offsets[number]:010d} 00000 n \n".encode("ascii")
    encrypt_entry = b" /Encrypt 3 0 R" if encrypt else b""
    output += (
        b"trailer\n<< /Size %d /Root 1 0 R" % (max(objects) + 1)
        + encrypt_entry
        + b" >>\nstartxref\n"
        + str(xref_offset).encode("ascii")
        + b"\n%%EOF\n"
    )
    return bytes(output)


def snapshot_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run_text_pipeline(tmp_path: Path):
    source = pri3_source()
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher()
    results = {
        "discovery": run_discovery(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20),
        "verification": run_verification(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20),
        "acquisition": run_acquisition(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20),
        "normalization": run_normalization(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20),
    }
    assert all(result["status"] == "ok" for result in results.values())
    return source, store, fetcher, results


# ---------------------------------------------------------------------------
# Raw PDF extraction


def test_pdf_extraction_preserves_deterministic_page_locators_and_blank_pages():
    pdf = make_pdf(
        [
            [b"Page one paragraph one.", b"Page one paragraph two."],
            [],
            [b"Page three paragraph on Isaiah."],
        ],
        compress=True,
    )
    doc = normalize_transcript(
        pdf,
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-pdf",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
        content_type="application/pdf",
    )
    again = normalize_transcript(
        pdf,
        source_id="pri3-teaching",
        episode_id="pri3-teaching:ep-pdf",
        source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
        content_type="application/pdf",
    )
    assert doc == again
    assert doc["normalization_version"] == NORMALIZATION_VERSION
    assert doc["content_type"] == "application/pdf"
    assert doc["page_count"] == 3
    assert doc["locator_types"] == ["page", "chunk", "paragraph"]
    assert [paragraph["page_number"] for paragraph in doc["paragraphs"]] == [1, 1, 3]
    assert "pdf_text_extracted" in doc["quality_flags"]
    assert [locator["start_page"] for locator in doc["locators"] if locator["type"] == "page"] == [1, 2, 3]
    assert doc["transcript_sha256"] == hashlib.sha256(pdf).hexdigest()
    assert "Page one paragraph one." in doc["normalized_text"]
    assert "Page three paragraph on Isaiah." in doc["normalized_text"]


@pytest.mark.parametrize(
    ("pdf", "content_type", "expected_code"),
    [
        (b"%PDF-1.4 binary", "application/pdf", "TRANSCRIPT_MALFORMED"),
        (b"", "application/pdf", "TRANSCRIPT_MALFORMED"),
        (make_pdf([[b"Truncated page."]])[:80], "application/pdf", "TRANSCRIPT_MALFORMED"),
        (make_pdf([[]]), "application/pdf", "TRANSCRIPT_EMPTY"),
        (make_pdf([[b"Encrypted page."]], encrypt=True), "application/pdf", "TRANSCRIPT_UNSUPPORTED"),
        (make_pdf([[b"Unsupported filter."]], filter_name=b"DCTDecode"), "application/pdf", "TRANSCRIPT_UNSUPPORTED"),
    ],
)
def test_pdf_malformed_or_unsupported_fixtures_fail_closed(pdf, content_type, expected_code):
    with pytest.raises(TranscriptError) as excinfo:
        normalize_transcript(
            pdf,
            source_id="pri3-teaching",
            episode_id="pri3-teaching:ep-bad-pdf",
            source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
            content_type=content_type,
        )
    assert excinfo.value.code == expected_code


def test_pdf_truncated_stream_length_mismatch_fails_closed():
    good = make_pdf([[b"Page with a stream."]])
    tampered = good.replace(b"/Length 50", b"/Length 999")
    with pytest.raises(TranscriptError) as excinfo:
        normalize_transcript(
            tampered,
            source_id="pri3-teaching",
            episode_id="pri3-teaching:ep-bad-stream",
            source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
            content_type="application/pdf",
        )
    assert excinfo.value.code == "TRANSCRIPT_MALFORMED"


def test_pdf_bad_flate_bytes_fail_closed():
    # Valid PDF structure with a FlateDecode stream whose bytes are not valid zlib data.
    stream = b"BT /F1 12 Tf 72 720 Td (Page with bad flate.) Tj ET"
    compressed = zlib.compress(stream)
    bad_pdf = make_pdf([[b"Page with bad flate."]], compress=True)
    bad_pdf = bad_pdf.replace(compressed, b"not-zlib-data")
    # Keep the declared length consistent with the replacement bytes so the Flate decoder fails.
    bad_pdf = bad_pdf.replace(
        f"/Length {len(compressed)}".encode(), f"/Length {len(b'not-zlib-data')}".encode()
    )
    with pytest.raises(TranscriptError) as excinfo:
        normalize_transcript(
            bad_pdf,
            source_id="pri3-teaching",
            episode_id="pri3-teaching:ep-bad-flate",
            source_origin_url="https://teaching.example.invalid/transcripts/0001.pdf",
            content_type="application/pdf",
        )
    assert excinfo.value.code == "TRANSCRIPT_MALFORMED"


def test_pdf_acquisition_and_normalization_end_to_end(tmp_path):
    source = pri3_source()
    specs = transport_specs()
    specs[PDF_URL] = {
        "status": 200,
        "headers": {"Content-Type": "application/pdf"},
        "body": make_pdf(
            [
                [b"Synthetic PDF transcript page one."],
                [b"Synthetic PDF transcript page two."],
            ]
        ),
    }
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher(make_transport(specs))
    for runner in (run_discovery, run_verification, run_acquisition, run_normalization):
        result = runner(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)
        assert result["status"] == "ok"
    acquisition = [
        record
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
        if (record.get("details") or {}).get("transcript_url") == PDF_URL
    ]
    assert len(acquisition) == 1
    episode_id = acquisition[0]["episode_id"]
    normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    doc = store.read_normalized(
        "pri3-teaching", episode_id, normalization["details"]["normalized_document_sha256"]
    )
    assert doc["content_type"] == "application/pdf"
    assert doc["page_count"] == 2
    assert [paragraph["page_number"] for paragraph in doc["paragraphs"]] == [1, 2]
    assert "page" in doc["locator_types"]


def test_interrupted_pdf_extraction_leaves_no_partial_normalization_and_recovers(tmp_path, monkeypatch):
    source = pri3_source()
    specs = transport_specs()
    specs[PDF_URL] = {
        "status": 200,
        "headers": {"Content-Type": "application/pdf"},
        "body": make_pdf([[b"Synthetic interrupted PDF page."]]),
    }
    store = StateStore(tmp_path / "state")
    fetcher = make_fetcher(make_transport(specs))
    for runner in (run_discovery, run_verification, run_acquisition):
        assert runner(source, store=store, fetcher=fetcher, clock=fixed_clock, limit=20)["status"] == "ok"
    acquisition = [
        record
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
        if (record.get("details") or {}).get("transcript_url") == PDF_URL
    ]
    assert len(acquisition) == 1
    episode_id = acquisition[0]["episode_id"]
    before = snapshot_tree(tmp_path / "state")

    def interrupt_extraction(_data):
        raise KeyboardInterrupt("simulated PDF extraction interruption")

    monkeypatch.setattr(transcript_module, "extract_pdf_pages", interrupt_extraction)
    with pytest.raises(KeyboardInterrupt):
        run_normalization(
            source,
            store=store,
            fetcher=fetcher,
            clock=fixed_clock,
            limit=20,
            only_episode=episode_id,
        )
    assert store.latest_checkpoint("pri3-teaching", "normalization", episode_id) is None
    assert snapshot_tree(tmp_path / "state") == before

    monkeypatch.undo()
    retry = run_normalization(
        source,
        store=store,
        fetcher=fetcher,
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
    )
    assert retry["status"] == "ok"
    assert retry["processed_count"] == 1
    normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    assert normalization is not None
    assert normalization["status"] == "complete"
    doc = store.read_normalized(
        "pri3-teaching", episode_id, normalization["details"]["normalized_document_sha256"]
    )
    assert "Synthetic interrupted PDF page." in doc["normalized_text"]


# ---------------------------------------------------------------------------
# Bounded same-URL refresh and checksum revalidation


def test_unchanged_source_refresh_performs_zero_writes_and_keeps_revisions(tmp_path):
    source, store, fetcher, results = run_text_pipeline(tmp_path)
    episode_id = sorted(
        record["episode_id"]
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
    )[0]
    old_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    before = snapshot_tree(tmp_path / "state")

    summary = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
    )
    assert summary["status"] == "ok"
    assert summary["changed_count"] == 0
    assert summary["unchanged_count"] == 1
    assert summary["processed_count"] == 1
    assert summary["writes"] == 0
    assert summary["network_requests"] == 1
    assert summary["results"][0]["status"] == "unchanged"
    assert summary["results"][0]["writes"] == 0
    assert summary["results"][0]["revision"] == old_acquisition["revision"]
    assert snapshot_tree(tmp_path / "state") == before
    assert store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)["revision"] == 1
    assert len(store.list_checkpoint_records("pri3-teaching", "acquisition", episode_id)) == 1
    assert results["acquisition"]["status"] == "ok"


def test_changed_source_refresh_preserves_history_and_creates_new_revisions(tmp_path):
    source, store, fetcher, _results = run_text_pipeline(tmp_path)
    episode_id = sorted(
        record["episode_id"]
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
    )[0]
    old_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    old_normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    old_checksum = old_acquisition["details"]["checksum_sha256"]
    old_doc = store.read_normalized(
        "pri3-teaching", episode_id, old_normalization["details"]["normalized_document_sha256"]
    )
    transcript_url = old_acquisition["details"]["transcript_url"]
    specs = transport_specs()
    specs[transcript_url] = {
        "status": 200,
        "headers": {"Content-Type": "text/plain"},
        "body": "Refreshed synthetic paragraph one.\n\nRefreshed synthetic paragraph two.\n",
    }
    old_manifest = store.load_cache_manifest("pri3-teaching")
    source_revision = source.get("revision")
    summary = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(make_transport(specs)),
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
    )
    assert summary["status"] == "ok"
    assert summary["changed_count"] == 1
    assert summary["unchanged_count"] == 0
    assert summary["processed_count"] == 1
    assert summary["network_requests"] == 1
    assert summary["results"][0]["status"] == "changed"
    assert summary["results"][0]["source_revision"] == source_revision
    new_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    assert new_acquisition["revision"] == 2
    assert new_acquisition["details"]["refresh"] is True
    assert new_acquisition["details"]["checksum_sha256"] != old_checksum
    assert new_acquisition["details"]["previous_checksum_sha256"] == old_checksum
    history = store.list_checkpoint_records("pri3-teaching", "acquisition", episode_id)
    assert [record["revision"] for record in history] == [1, 2]
    assert all(record.get("source_revision") == source_revision for record in history)
    manifest = store.load_cache_manifest("pri3-teaching")
    checksums = {entry["checksum_sha256"] for entry in manifest["entries"]}
    assert old_checksum in checksums
    assert new_acquisition["details"]["checksum_sha256"] in checksums
    assert len(manifest["entries"]) >= len(old_manifest["entries"]) + 1
    assert store.cache_blob_path("pri3-teaching", old_checksum).is_file()
    assert store.cache_blob_path("pri3-teaching", new_acquisition["details"]["checksum_sha256"]).is_file()

    normalized = run_normalization(
        source,
        store=store,
        fetcher=fetcher,
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
    )
    assert normalized["status"] == "ok"
    assert normalized["processed_count"] == 1
    new_normalization = store.latest_checkpoint("pri3-teaching", "normalization", episode_id)
    assert new_normalization["revision"] == 2
    new_doc = store.read_normalized(
        "pri3-teaching", episode_id, new_normalization["details"]["normalized_document_sha256"]
    )
    assert new_doc["normalized_document_sha256"] != old_doc["normalized_document_sha256"]
    assert "Refreshed synthetic paragraph one." in new_doc["normalized_text"]
    history = store.list_checkpoint_records("pri3-teaching", "normalization", episode_id)
    assert [record["revision"] for record in history] == [1, 2]
    assert store.normalized_path(
        "pri3-teaching", episode_id, old_doc["normalized_document_sha256"]
    ).is_file()


def test_refresh_checksum_revalidation_detects_corrupt_cached_blob(tmp_path):
    source, store, _fetcher, _results = run_text_pipeline(tmp_path)
    episode_id = sorted(
        record["episode_id"]
        for record in store.all_latest_checkpoints("pri3-teaching", "acquisition").values()
    )[0]
    old_acquisition = store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)
    old_checksum = old_acquisition["details"]["checksum_sha256"]
    blob_path = store.cache_blob_path("pri3-teaching", old_checksum)
    blob_path.write_bytes(b"corrupted cached bytes")
    before_refresh = snapshot_tree(tmp_path / "state")
    manifest_path = store.cache_manifest_path("pri3-teaching")
    manifest_snapshot = manifest_path.read_bytes()

    summary = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
        only_episode=episode_id,
    )
    assert summary["status"] == "error"
    assert summary["failed_count"] == 1
    assert summary["changed_count"] == 0
    assert summary["writes"] == 0
    assert summary["network_requests"] == 0
    error = summary["results"][0]["error"]
    assert error["code"] == "CACHE_INTEGRITY_ERROR"
    assert snapshot_tree(tmp_path / "state") == before_refresh
    assert manifest_path.read_bytes() == manifest_snapshot
    assert store.latest_checkpoint("pri3-teaching", "acquisition", episode_id)["revision"] == 1


def test_refresh_dry_run_and_authorization_gate_make_zero_writes(tmp_path):
    source, store, _fetcher, _results = run_text_pipeline(tmp_path)
    before = snapshot_tree(tmp_path / "state")
    dry = run_refresh(source, store=store, clock=fixed_clock, limit=20, dry_run=True)
    assert dry["status"] == "dry_run"
    assert dry["dry_run"] is True
    assert dry["writes"] == 0
    assert dry["network_requests"] == 0
    assert dry["changed_count"] == 0
    assert all(entry["action"] == "would_refresh_transcript" for entry in dry["planned"])
    assert snapshot_tree(tmp_path / "state") == before

    blocked_source = copy.deepcopy(source)
    blocked_source["rights"]["acquisition"]["status"] = "unknown"
    blocked_source["rights"]["acquisition"]["evidence_ref"] = None
    blocked_source["rights"]["acquisition"]["decided_at"] = None
    blocked = run_refresh(
        blocked_source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=20,
    )
    assert blocked["status"] == "blocked"
    assert blocked["writes"] == 0
    assert blocked["network_requests"] == 0
    assert blocked["blocked_reason"]["details"]["rights_dimension"] == "acquisition"
    assert snapshot_tree(tmp_path / "state") == before


def test_refresh_is_bounded_and_reports_has_more(tmp_path):
    source, store, _fetcher, _results = run_text_pipeline(tmp_path)
    first = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=1,
        offset=0,
    )
    assert first["status"] == "ok"
    assert first["processed_count"] == 1
    assert first["unchanged_count"] == 1
    assert first["has_more"] is True
    assert first["network_requests"] == 1
    second = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=1,
        offset=1,
    )
    assert second["processed_count"] == 1
    assert second["has_more"] is True
    assert second["results"][0]["episode_id"] != first["results"][0]["episode_id"]
    third = run_refresh(
        source,
        store=store,
        fetcher=make_fetcher(),
        clock=fixed_clock,
        limit=1,
        offset=2,
    )
    assert third["processed_count"] == 1
    assert third["has_more"] is False


# ---------------------------------------------------------------------------
# Deployment include boundary and packaging with generic publication artifacts


def test_vercel_include_boundary_excludes_private_and_unpublished_research():
    audit = vercel_package.audit_vercel_include_boundary()
    assert audit["include_files_length"] <= 256
    assert audit["broad_data_glob_present"] is False
    assert audit["publication_patterns_explicit"] is True
    assert audit["violations"] == []
    assert audit["safe_for_private_or_unpublished_research"] is True
    assert vercel_package.matches_vercel_include("bhf_web/data/naked_bible_public.json")
    assert vercel_package.matches_vercel_include("bhf_web/data/podcast_public_sources.json")
    assert vercel_package.matches_vercel_include(
        "bhf_web/data/podcast-publication/alpha/alpha.public.json"
    )
    assert vercel_package.matches_vercel_include(
        "bhf_web/data/podcast-publication/alpha/alpha.manifest.json"
    )
    for unsafe in (
        "bhf_web/data/private_research.json",
        "bhf_web/data/podcast_publication_private.json",
        "bhf_web/data/podcast-publication/alpha/alpha.private.json",
        "bhf_web/data/podcast-publication/alpha/alpha.draft.json",
        "bhf_web/data/podcast-publication/alpha/notes.txt",
        "bhf_web/data/podcast-publication/alpha/nested/alpha.public.json",
        "bhf_web/data/podcast-publication/alpha.public.json",
        "bhf_web/data/podcast-publication/alpha/alpha.public.json.tmp",
    ):
        assert vercel_package.matches_vercel_include(unsafe) is False, unsafe

    enabled = {"alpha"}
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/podcast-publication/alpha/alpha.public.json", enabled
    )[0] == "safe_publication"
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/podcast-publication/alpha/alpha.manifest.json", enabled
    )[0] == "safe_publication"
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/podcast-publication/private/private.public.json", enabled
    )[0] == "violation"
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/podcast-publication/alpha/other.public.json", enabled
    )[0] == "violation"
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/podcast-publication/alpha/alpha.private.json", enabled
    )[0] == "violation"
    assert vercel_package.classify_vercel_data_path(
        "bhf_web/data/private_research.json", enabled
    )[0] == "violation"


def test_vercel_and_docker_ignore_whitelist_only_public_publication_artifacts():
    public = "bhf_web/data/podcast-publication/alpha/alpha.public.json"
    manifest = "bhf_web/data/podcast-publication/alpha/alpha.manifest.json"
    unsafe = [
        "bhf_web/data/podcast-publication/alpha/alpha.private.json",
        "bhf_web/data/podcast-publication/alpha/notes.txt",
        "bhf_web/data/podcast-publication/alpha/alpha.public.json.tmp",
        "bhf_web/data/podcast-publication/alpha/nested/alpha.public.json",
    ]
    assert vercel_package.is_excluded(public) is False
    assert vercel_package.is_excluded(manifest) is False
    for path in unsafe:
        assert vercel_package.is_excluded(path) is True, path

    docker_entries = [
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]

    def docker_matches(path: str, entry: str) -> bool:
        normalized = path.strip("/")
        pattern = entry.rstrip("/")
        if pattern.endswith("/**"):
            prefix = pattern[:-3].rstrip("/")
            return normalized == prefix or normalized.startswith(prefix + "/")
        return vercel_package._glob_to_regex(pattern).match(normalized) is not None

    def docker_excluded(path: str) -> bool:
        excluded = False
        for entry in docker_entries:
            if entry.startswith("!"):
                if docker_matches(path, entry[1:]):
                    excluded = False
                continue
            if docker_matches(path, entry):
                excluded = True
        return excluded

    assert docker_excluded(public) is False
    assert docker_excluded(manifest) is False
    for path in unsafe:
        assert docker_excluded(path) is True, path


def test_packaging_configuration_excludes_nested_generic_publication_artifacts():
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    bhf_web_data = project["tool"]["setuptools"]["package-data"]["bhf_web"]
    assert "data/*.json" in bhf_web_data
    assert all("podcast-publication" not in entry and "**/*.json" not in entry for entry in bhf_web_data)
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    assert "podcast-publication" not in manifest
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY . ." in dockerfile
    assert "bhf_web/data/podcast-publication/**" in (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "bhf_web/data/podcast-publication/**" in (ROOT / ".vercelignore").read_text(encoding="utf-8")
