#!/usr/bin/env python3
"""Podcast research CLI for PRI2 validation, PRI3 stages, PRI4 queue work, and PRI5 validation.

PRI2 commands are read-only validation commands. PRI3 adds resumable discovery,
metadata verification, authorized source acquisition, transcript
normalization, status, dry-run, retry, and local temp-file recovery. PRI4 adds
an isolated SQLite job queue, prompt templates, proposal inbox ingestion,
worker sessions, leases, recovery, pause/resume/retry/cancel, and history. PRI5
adds deterministic checkpoint validation, chunk coverage reports, and duplicate
detection over accepted observations. Queue commands write only to the isolated
local state root; dry-run performs no persistent writes and no network requests.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from framework.research.podcasts import naked_bible_adapter as adapter
from framework.research.podcasts.validators import (
    find_episode_in_source,
    find_source,
    load_source_episodes,
    validate_observation,
    validate_proposal,
    validate_public_artifact,
    validate_registry,
)
from framework.research.podcasts.fetching import FixtureTransport, SafeFetcher
from framework.research.podcasts.pipeline import (
    recover_state,
    run_acquisition,
    run_discovery,
    run_local_import,
    run_normalization,
    run_refresh,
    run_verification,
)
from framework.research.podcasts.orchestration import PodcastQueueService
from framework.research.podcasts.extraction_pipeline import ResearchExtractionPipeline
from framework.research.podcasts.prompts import (
    BASE_TEMPLATE_ID,
    BASE_TEMPLATE_PATH,
    PRI5_TEMPLATE_ID,
    PRI5_TEMPLATE_PATH,
    PromptTemplateError,
    validate_template_content,
)
from framework.research.podcasts.queue import QueueError
from framework.research.podcasts.schema_versions import SCHEMA_VERSIONS
from framework.research.podcasts.security import SecurityError
from framework.research.podcasts.storage import StateStore, resolve_state_root
from framework.research.podcasts.backend import ResearchBackend
from framework.research.podcasts.review import ReviewError
from framework.research.podcasts.rights import RightsError
from framework.research.podcasts.eligibility import EligibilityError
from framework.research.podcasts.publication import PublicationError

from datetime import datetime, timezone

DEFAULT_REGISTRY = ROOT / "framework/research/podcasts/sources.json"
DEFAULT_FIXTURES = ROOT / "tests/fixtures/podcast_research"
DEFAULT_SCHEMA_DIR = ROOT / "framework/research/podcasts/schema"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _result(valid: bool, errors: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "valid": valid,
        "error_count": len(errors),
        "errors": errors,
    }
    payload.update(extra)
    return payload


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cmd_source_validate(args: argparse.Namespace) -> int:
    registry_path = Path(args.registry)
    registry = _load_json(registry_path)
    errors = validate_registry(registry, base_dir=Path(args.base_dir))
    sources = registry.get("sources") if isinstance(registry, dict) else registry
    source_count = len(sources) if isinstance(sources, list) else 0
    episode_count = 0
    if isinstance(sources, list):
        for source in sources:
            if isinstance(source, dict):
                episode_count += len(load_source_episodes(source, base_dir=Path(args.base_dir)))
    payload = _result(
        not errors,
        errors,
        registry=str(registry_path),
        source_count=source_count,
        episode_count=episode_count,
    )
    _print_json(payload)
    return 0 if not errors else 1


def _cmd_source_list(args: argparse.Namespace) -> int:
    registry = _load_json(Path(args.registry))
    sources = registry.get("sources") if isinstance(registry, dict) else []
    rows = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        podcast = source.get("podcast") if isinstance(source.get("podcast"), dict) else {}
        rows.append({
            "source_id": source.get("source_id"),
            "collection_id": source.get("collection_id"),
            "name": podcast.get("name"),
            "revision": source.get("revision"),
            "episode_count": len(load_source_episodes(source, base_dir=Path(args.base_dir))),
            "adapter": (source.get("adapter") or {}).get("id"),
        })
    if args.json:
        _print_json({"sources": rows})
    else:
        for row in rows:
            print(f"{row['source_id']}\t{row['name']}\trev={row['revision']}\tepisodes={row['episode_count']}")
    return 0


def _cmd_source_show(args: argparse.Namespace) -> int:
    registry = _load_json(Path(args.registry))
    source = find_source(registry, args.source)
    if source is None:
        _print_json(_result(False, [{"code": "OBSERVATION_SOURCE_UNKNOWN", "path": "sources", "message": "Unknown source_id."}]))
        return 1
    _print_json(source)
    return 0


def _cmd_validate_observation(args: argparse.Namespace) -> int:
    registry = _load_json(Path(args.registry))
    observation = _load_json(Path(args.observation))
    source = find_source(registry, observation.get("source_id"))
    episode = None
    if source is not None:
        episode_id = args.episode or observation.get("episode_id")
        episode = find_episode_in_source(source, episode_id, base_dir=Path(args.base_dir))
    errors = validate_observation(
        observation,
        source=source,
        episode=episode,
        base_dir=Path(args.base_dir),
    )
    payload = _result(not errors, errors, observation_id=observation.get("observation_id"))
    _print_json(payload)
    return 0 if not errors else 1


def _cmd_validate_proposal(args: argparse.Namespace) -> int:
    registry = _load_json(Path(args.registry))
    proposal_path = Path(args.proposal)
    raw_bytes = proposal_path.read_bytes()
    try:
        proposal = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        payload = _result(False, [{
            "code": "PROPOSAL_FILE_INVALID",
            "path": "proposal",
            "message": f"Proposal file is not complete valid JSON: {type(exc).__name__}",
        }])
        _print_json(payload)
        return 1
    assignment = _load_json(Path(args.assignment)) if args.assignment else None
    prompt_bytes = Path(args.prompt).read_bytes() if args.prompt else None
    errors = validate_proposal(
        proposal,
        registry=registry,
        assignment=assignment,
        prompt_bytes=prompt_bytes,
        proposal_bytes=raw_bytes,
        base_dir=Path(args.base_dir),
    )
    payload = _result(
        not errors,
        errors,
        proposal_id=proposal.get("proposal_id") if isinstance(proposal, dict) else None,
    )
    _print_json(payload)
    return 0 if not errors else 1


def _cmd_naked_bible_round_trip(args: argparse.Namespace) -> int:
    archive = adapter.read_archive(Path(args.archive) if args.archive else adapter.ARCHIVE_PATH)
    universal = adapter.map_archive_to_universal(archive)
    restored = adapter.map_universal_to_archive(universal)
    equal = restored == archive
    payload = {
        "valid": equal,
        "archive": str(Path(args.archive) if args.archive else adapter.ARCHIVE_PATH),
        "episodes": len(universal.get("episodes") or []),
        "observations": len(universal.get("observations") or []),
        "top_level_keys": len(archive),
        "round_trip_equal": equal,
    }
    _print_json(payload)
    return 0 if equal else 1


def _cmd_fixtures_validate(args: argparse.Namespace) -> int:
    fixtures = Path(args.fixtures_dir)
    registry = _load_json(fixtures / "sources.json")
    errors: list[dict[str, Any]] = []
    checks = []
    registry_errors = validate_registry(registry, base_dir=Path(args.base_dir))
    errors.extend({"check": "registry", **error} for error in registry_errors)
    checks.append({"check": "registry_sources", "valid": not registry_errors, "sources": len(registry.get("sources", []))})

    proposal_path = fixtures / "proposal.json"
    proposal_errors = validate_proposal(
        _load_json(proposal_path),
        registry=registry,
        prompt_bytes=(fixtures / "prompt.txt").read_bytes(),
        proposal_bytes=proposal_path.read_bytes(),
        base_dir=Path(args.base_dir),
    )
    errors.extend({"check": "proposal", **error} for error in proposal_errors)
    checks.append({"check": "proposal", "valid": not proposal_errors})

    artifact_errors = validate_public_artifact(_load_json(fixtures / "public_artifact.json"), registry=registry)
    errors.extend({"check": "public_artifact", **error} for error in artifact_errors)
    checks.append({"check": "public_artifact", "valid": not artifact_errors})

    locators_payload = _load_json(fixtures / "locators.json")
    locator_errors = []
    source = find_source(registry, "example-podcast")
    episode = find_episode_in_source(source, "example-podcast:ep-0001", base_dir=Path(args.base_dir)) if source else None
    for index, locator in enumerate(locators_payload.get("locators") or []):
        from framework.research.podcasts.validators import _validate_locator

        path = f"locators[{index}]"
        _validate_locator(locator, path=path, errors=locator_errors, source=source, episode=episode)
    errors.extend({"check": "locators", **error} for error in locator_errors)
    checks.append({"check": "locators", "valid": not locator_errors, "locators": len(locators_payload.get("locators") or [])})

    pri3_registry_path = fixtures / "pri3" / "registry.json"
    if pri3_registry_path.is_file():
        pri3_registry = _load_json(pri3_registry_path)
        pri3_errors = validate_registry(pri3_registry, base_dir=Path(args.base_dir))
        errors.extend({"check": "pri3_registry", **error} for error in pri3_errors)
        checks.append({
            "check": "pri3_registry",
            "valid": not pri3_errors,
            "sources": len(pri3_registry.get("sources", [])),
        })
    pri3_transport_path = fixtures / "pri3" / "transport.json"
    if pri3_transport_path.is_file():
        try:
            transport_payload = _load_json(pri3_transport_path)
            transport_valid = isinstance(transport_payload, dict) and isinstance(transport_payload.get("responses"), dict)
        except (OSError, ValueError):
            transport_valid = False
        checks.append({"check": "pri3_transport", "valid": transport_valid})
        if not transport_valid:
            errors.append({"check": "pri3_transport", "code": "FIXTURE_INVALID", "path": "responses", "message": "Invalid PRI3 transport fixture."})

    pri4_registry_path = fixtures / "pri4" / "registry.json"
    if pri4_registry_path.is_file():
        pri4_registry = _load_json(pri4_registry_path)
        pri4_errors = validate_registry(pri4_registry, base_dir=Path(args.base_dir))
        errors.extend({"check": "pri4_registry", **error} for error in pri4_errors)
        checks.append({
            "check": "pri4_registry",
            "valid": not pri4_errors,
            "sources": len(pri4_registry.get("sources", [])),
        })
    template_errors = validate_template_content(BASE_TEMPLATE_PATH.read_text(encoding="utf-8"))
    errors.extend({"check": "prompt_template", **error} for error in template_errors)
    checks.append({"check": "prompt_template", "valid": not template_errors, "path": "framework/research/podcasts/prompt_templates/research_extraction_v1.txt"})
    pri5_registry_path = fixtures / "pri5" / "registry.json"
    if pri5_registry_path.is_file():
        pri5_registry = _load_json(pri5_registry_path)
        pri5_errors = validate_registry(pri5_registry, base_dir=Path(args.base_dir))
        errors.extend({"check": "pri5_registry", **error} for error in pri5_errors)
        checks.append({
            "check": "pri5_registry",
            "valid": not pri5_errors,
            "sources": len(pri5_registry.get("sources", [])),
        })
    pri5_template_errors = validate_template_content(PRI5_TEMPLATE_PATH.read_text(encoding="utf-8"))
    errors.extend({"check": "prompt_template_pri5", **error} for error in pri5_template_errors)
    checks.append({"check": "prompt_template_pri5", "valid": not pri5_template_errors, "path": "framework/research/podcasts/prompt_templates/research_extraction_v2.txt"})
    pri6_registry_path = fixtures / "pri6" / "registry.json"
    if pri6_registry_path.is_file():
        pri6_registry = _load_json(pri6_registry_path)
        pri6_errors = validate_registry(pri6_registry, base_dir=Path(args.base_dir))
        errors.extend({"check": "pri6_registry", **error} for error in pri6_errors)
        checks.append({
            "check": "pri6_registry",
            "valid": not pri6_errors,
            "sources": len(pri6_registry.get("sources", [])),
        })

    payload = _result(not errors, errors, checks=checks)
    _print_json(payload)
    return 0 if not errors else 1


def _cmd_schema_list(args: argparse.Namespace) -> int:
    schema_dir = Path(args.schema_dir)
    rows = []
    for path in sorted(schema_dir.glob("*.schema.json")):
        payload = _load_json(path)
        rows.append({
            "file": path.name,
            "title": payload.get("title"),
            "schema_version": SCHEMA_VERSIONS.get(path.name),
            "draft": payload.get("$schema"),
        })
    _print_json({"schemas": rows, "schema_versions": SCHEMA_VERSIONS})
    return 0


def _stage_clock() -> datetime:
    return datetime.now(timezone.utc)


def _stage_fetcher(args: argparse.Namespace) -> SafeFetcher:
    if getattr(args, "transport_fixture", None):
        transport = FixtureTransport.from_file(Path(args.transport_fixture))
        return SafeFetcher(
            transport=transport,
            resolver=lambda host: ["93.184.216.34"],
            clock=_stage_clock,
            max_retries=args.max_retries,
            sleep=lambda seconds: None,
        )
    return SafeFetcher(clock=_stage_clock, max_retries=args.max_retries)


def _stage_exit_code(summary: dict[str, Any]) -> int:
    if summary.get("dry_run"):
        return 0
    status = summary.get("status")
    if status == "ok":
        return 0
    if status in {"paused", "blocked"}:
        return 2
    return 1


def _resolve_stage_source(args: argparse.Namespace) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    try:
        registry = _load_json(Path(args.registry))
    except (OSError, ValueError) as exc:
        return None, {"code": "REGISTRY_LOAD_ERROR", "message": f"Could not load registry: {type(exc).__name__}"}
    source = find_source(registry, args.source)
    if source is None:
        return None, {
            "code": "OBSERVATION_SOURCE_UNKNOWN",
            "message": "Unknown source_id in registry.",
            "source_id": args.source,
        }
    return source, None


def _run_stage_command(args: argparse.Namespace, stage_fn: Any, stage_name: str) -> int:
    source, error = _resolve_stage_source(args)
    if error is not None:
        payload = {"stage": stage_name, "source_id": args.source, "status": "error", "errors": [error], "error": error}
        _print_json(payload)
        return 1
    assert source is not None
    try:
        state_root = resolve_state_root(args.state_dir, root=ROOT)
    except SecurityError as exc:
        payload = {
            "stage": stage_name,
            "source_id": args.source,
            "status": "error",
            "error": exc.as_dict(),
            "errors": [exc.as_dict()],
        }
        _print_json(payload)
        return 1
    store = StateStore(state_root, dry_run=args.dry_run)
    fetcher = _stage_fetcher(args)
    try:
        summary = stage_fn(
            source,
            store=store,
            fetcher=fetcher,
            limit=args.limit,
            offset=args.offset,
            batch_size=args.batch_size,
            dry_run=args.dry_run,
            force=args.force,
            reset_pause=args.reset_pause,
            only_episode=args.episode,
            base_dir=Path(args.base_dir),
        )
    except SecurityError as exc:
        summary = {
            "stage": stage_name,
            "source_id": args.source,
            "status": "error",
            "error": exc.as_dict(),
            "errors": [exc.as_dict()],
        }
    _print_json(summary)
    return _stage_exit_code(summary)


def _cmd_discover(args: argparse.Namespace) -> int:
    return _run_stage_command(args, run_discovery, "discovery")


def _cmd_verify_metadata(args: argparse.Namespace) -> int:
    return _run_stage_command(args, run_verification, "verification")


def _cmd_acquire(args: argparse.Namespace) -> int:
    return _run_stage_command(args, run_acquisition, "acquisition")


def _cmd_normalize(args: argparse.Namespace) -> int:
    return _run_stage_command(args, run_normalization, "normalization")


def _cmd_import_local(args: argparse.Namespace) -> int:
    source, error = _resolve_stage_source(args)
    if error is not None:
        payload = {"stage": "acquisition", "method": "operator_local_import", "source_id": args.source, "status": "error", "errors": [error], "error": error}
        _print_json(payload)
        return 1
    assert source is not None
    try:
        state_root = resolve_state_root(args.state_dir, root=ROOT)
    except SecurityError as exc:
        payload = {
            "stage": "acquisition",
            "method": "operator_local_import",
            "source_id": args.source,
            "status": "error",
            "error": exc.as_dict(),
            "errors": [exc.as_dict()],
        }
        _print_json(payload)
        return 1
    store = StateStore(state_root, dry_run=args.dry_run)
    try:
        summary = run_local_import(
            source,
            store=store,
            episode_id=args.episode,
            file_path=args.file,
            clock=_stage_clock,
            content_type=args.content_type,
            provider=args.provider,
            provider_reference=args.provider_reference,
            dry_run=args.dry_run,
            force=args.force,
            base_dir=Path(args.base_dir),
        )
    except SecurityError as exc:
        summary = {
            "stage": "acquisition",
            "method": "operator_local_import",
            "source_id": args.source,
            "status": "error",
            "error": exc.as_dict(),
            "errors": [exc.as_dict()],
        }
    _print_json(summary)
    return _stage_exit_code(summary)


def _cmd_refresh(args: argparse.Namespace) -> int:
    return _run_stage_command(args, run_refresh, "refresh")


def _cmd_retry(args: argparse.Namespace) -> int:
    stage_map = {
        "discovery": (run_discovery, "discovery"),
        "discover": (run_discovery, "discovery"),
        "verification": (run_verification, "verification"),
        "verify-metadata": (run_verification, "verification"),
        "acquisition": (run_acquisition, "acquisition"),
        "acquire": (run_acquisition, "acquisition"),
        "refresh": (run_refresh, "refresh"),
        "normalization": (run_normalization, "normalization"),
        "normalize": (run_normalization, "normalization"),
    }
    stage_fn, stage_name = stage_map[args.stage]
    return _run_stage_command(args, stage_fn, stage_name)


def _cmd_status(args: argparse.Namespace) -> int:
    try:
        state_root = resolve_state_root(args.state_dir, root=ROOT)
    except SecurityError as exc:
        _print_json({"status": "error", "error": exc.as_dict(), "errors": [exc.as_dict()]})
        return 1
    store = StateStore(state_root, dry_run=True)
    if not args.source:
        source_ids = store.list_sources()
        summaries = [store.status_summary(source_id) for source_id in source_ids]
        if getattr(args, "cache_only", False):
            summaries = [
                {
                    "schema_version": summary["schema_version"],
                    "source_id": summary["source_id"],
                    "state_root": summary["state_root"],
                    "cache": summary["cache"],
                    "normalized_document_count": summary["normalized_document_count"],
                    "temp_files": summary["temp_files"],
                }
                for summary in summaries
            ]
        _print_json({
            "schema_version": "1.0",
            "state_root": str(state_root),
            "source_count": len(summaries),
            "sources": summaries,
            "temp_files": store.temp_file_relative_names(),
        })
        return 0
    summary = store.status_summary(args.source)
    if getattr(args, "cache_only", False):
        summary = {
            "schema_version": summary["schema_version"],
            "source_id": summary["source_id"],
            "state_root": summary["state_root"],
            "cache": summary["cache"],
            "normalized_document_count": summary["normalized_document_count"],
            "temp_files": summary["temp_files"],
        }
    _print_json(summary)
    return 0


def _cmd_recover(args: argparse.Namespace) -> int:
    try:
        state_root = resolve_state_root(args.state_dir, root=ROOT)
    except SecurityError as exc:
        _print_json({"status": "error", "error": exc.as_dict(), "errors": [exc.as_dict()]})
        return 1
    store = StateStore(state_root, dry_run=args.dry_run)
    payload = recover_state(store, dry_run=args.dry_run)
    _print_json(payload)
    return 0


def _add_stage_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", required=True)
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--base-dir", default=str(ROOT))
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--max-batches", type=int, default=1)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--checkpoint", action="store_true")
    parser.add_argument("--transport-fixture", default=None, help="test-only mocked network transport fixture JSON")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--reset-pause", action="store_true")
    parser.add_argument("--episode", default=None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", default=str(ROOT), help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    source = sub.add_parser("source", help="validate or inspect the universal source registry")
    source_sub = source.add_subparsers(dest="source_command", required=True)
    validate = source_sub.add_parser("validate", help="validate registry sources and episodes")
    validate.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    validate.add_argument("--base-dir", default=str(ROOT))
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(handler=_cmd_source_validate)
    listing = source_sub.add_parser("list", help="list registry sources")
    listing.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    listing.add_argument("--base-dir", default=str(ROOT))
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(handler=_cmd_source_list)
    show = source_sub.add_parser("show", help="show one registry source record")
    show.add_argument("--source", required=True)
    show.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    show.add_argument("--base-dir", default=str(ROOT))
    show.add_argument("--json", action="store_true")
    show.set_defaults(handler=_cmd_source_show)

    proposal = sub.add_parser("validate-proposal", help="validate a proposal envelope file")
    proposal.add_argument("--proposal", required=True)
    proposal.add_argument("--prompt", help="prompt file for prompt_sha256 verification")
    proposal.add_argument("--assignment", help="queue assignment JSON file")
    proposal.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    proposal.add_argument("--base-dir", default=str(ROOT))
    proposal.add_argument("--json", action="store_true")
    proposal.set_defaults(handler=_cmd_validate_proposal)

    observation = sub.add_parser("validate-observation", help="validate one observation JSON file")
    observation.add_argument("--observation", required=True)
    observation.add_argument("--source", help="source_id override")
    observation.add_argument("--episode", help="episode_id override")
    observation.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    observation.add_argument("--base-dir", default=str(ROOT))
    observation.add_argument("--json", action="store_true")
    observation.set_defaults(handler=_cmd_validate_observation)

    naked = sub.add_parser("naked-bible", help="read-only Naked Bible compatibility commands")
    naked_sub = naked.add_subparsers(dest="naked_command", required=True)
    round_trip = naked_sub.add_parser("round-trip", help="prove lossless archive round trip")
    round_trip.add_argument("--archive", help="archive path (default: tracked Naked Bible archive)")
    round_trip.add_argument("--json", action="store_true")
    round_trip.set_defaults(handler=_cmd_naked_bible_round_trip)

    fixtures = sub.add_parser("fixtures", help="validate synthetic PRI2 fixtures")
    fixtures_sub = fixtures.add_subparsers(dest="fixtures_command", required=True)
    fixtures_validate = fixtures_sub.add_parser("validate", help="validate fixture registry, proposal, artifact, and locators")
    fixtures_validate.add_argument("--fixtures-dir", default=str(DEFAULT_FIXTURES))
    fixtures_validate.add_argument("--base-dir", default=str(ROOT))
    fixtures_validate.add_argument("--json", action="store_true")
    fixtures_validate.set_defaults(handler=_cmd_fixtures_validate)

    schema = sub.add_parser("schema", help="inspect versioned JSON schemas")
    schema_sub = schema.add_subparsers(dest="schema_command", required=True)
    schema_list = schema_sub.add_parser("list", help="list schema files and versions")
    schema_list.add_argument("--schema-dir", default=str(DEFAULT_SCHEMA_DIR))
    schema_list.add_argument("--json", action="store_true")
    schema_list.set_defaults(handler=_cmd_schema_list)

    discover = sub.add_parser("discover", aliases=["discovery"], help="discover episodes from official feeds and archive pages")
    _add_stage_arguments(discover)
    discover.set_defaults(handler=_cmd_discover)

    verify = sub.add_parser("verify-metadata", aliases=["verify", "verification"], help="verify episode metadata against official pages")
    _add_stage_arguments(verify)
    verify.set_defaults(handler=_cmd_verify_metadata)

    acquire = sub.add_parser("acquire", aliases=["acquisition"], help="acquire authorized official transcript source bytes")
    _add_stage_arguments(acquire)
    acquire.set_defaults(handler=_cmd_acquire)

    normalize = sub.add_parser("normalize", aliases=["normalization"], help="normalize authorized local transcripts deterministically")
    _add_stage_arguments(normalize)
    normalize.set_defaults(handler=_cmd_normalize)

    import_local = sub.add_parser(
        "import-local",
        help="import an authorized operator-supplied local transcript file into the ignored cache",
    )
    import_local.add_argument("--source", required=True)
    import_local.add_argument("--episode", required=True)
    import_local.add_argument("--file", required=True, help="local file inside <state-dir>/imports/<source_id>/")
    import_local.add_argument("--content-type", default=None, help="declared content type (default: infer from extension)")
    import_local.add_argument("--provider", default=None, help="third-party transcript provider label (provenance only)")
    import_local.add_argument("--provider-reference", default=None, help="provider reference for provenance (not official host approval)")
    import_local.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    import_local.add_argument("--base-dir", default=str(ROOT))
    import_local.add_argument("--state-dir", default=None)
    import_local.add_argument("--dry-run", action="store_true")
    import_local.add_argument("--force", action="store_true")
    import_local.add_argument("--json", action="store_true")
    import_local.set_defaults(handler=_cmd_import_local)

    refresh = sub.add_parser("refresh", help="bounded same-URL transcript refresh with checksum revalidation")
    _add_stage_arguments(refresh)
    refresh.set_defaults(handler=_cmd_refresh)

    retry = sub.add_parser("retry", help="retry failed/paused stage work for one stage")
    _add_stage_arguments(retry)
    retry.add_argument(
        "--stage",
        required=True,
        choices=sorted(["discovery", "discover", "verification", "verify-metadata", "acquisition", "acquire", "refresh", "normalization", "normalize"]),
    )
    retry.set_defaults(handler=_cmd_retry)

    status = sub.add_parser("status", help="show local state, checkpoints, cache, and pause status")
    status.add_argument("--source", default=None)
    status.add_argument("--state-dir", default=None)
    status.add_argument("--json", action="store_true")
    _add_ignored_state_arguments(status)
    status.set_defaults(handler=_cmd_status)

    cache = sub.add_parser("cache", help="inspect the authorized local source cache")
    cache_sub = cache.add_subparsers(dest="cache_command", required=True)
    cache_status = cache_sub.add_parser("status", help="show cache manifest status")
    cache_status.add_argument("--source", default=None)
    cache_status.add_argument("--state-dir", default=None)
    cache_status.add_argument("--json", action="store_true")
    _add_ignored_state_arguments(cache_status)
    cache_status.set_defaults(handler=_cmd_status, cache_only=True)

    recover = sub.add_parser("recover", help="inspect or quarantine leftover temporary state files")
    recover.add_argument("--source", default=None)
    recover.add_argument("--state-dir", default=None)
    recover.add_argument("--dry-run", action="store_true")
    recover.add_argument("--json", action="store_true")
    _add_ignored_state_arguments(recover)
    recover.set_defaults(handler=_cmd_recover)

    queue = sub.add_parser("queue", help="local SQLite job queue and worker orchestration")
    queue_sub = queue.add_subparsers(dest="queue_command", required=True)

    q_init = queue_sub.add_parser("init", help="initialize the local queue database")
    _add_queue_state_arguments(q_init)
    q_init.add_argument("--dry-run", action="store_true")
    q_init.set_defaults(handler=_cmd_queue_init)

    q_enqueue = queue_sub.add_parser("enqueue", help="enqueue a bounded per-episode research job")
    _add_queue_state_arguments(q_enqueue)
    q_enqueue.add_argument("--source", required=True)
    q_enqueue.add_argument("--episode", action="append", required=True)
    q_enqueue.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    q_enqueue.add_argument("--stage", default="research-extraction")
    q_enqueue.add_argument("--adapter", default="freebuff-interactive")
    q_enqueue.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    q_enqueue.add_argument("--batch-size", type=int, default=5)
    q_enqueue.add_argument("--budget-minutes", type=int, default=45)
    q_enqueue.add_argument("--max-attempts", type=int, default=3)
    q_enqueue.add_argument("--priority", type=int, default=0)
    q_enqueue.add_argument("--dry-run", action="store_true")
    q_enqueue.set_defaults(handler=_cmd_queue_enqueue)

    q_next = queue_sub.add_parser("next-prompt", help="generate a self-contained prompt for unfinished episodes")
    _add_queue_state_arguments(q_next)
    q_next.add_argument("--job", required=True)
    q_next.add_argument("--budget-minutes", type=int, default=None)
    q_next.add_argument("--internal-cutoff-minutes", type=int, default=None)
    q_next.add_argument("--adapter", default=None)
    q_next.add_argument("--new-session", action="store_true")
    q_next.add_argument("--lease-seconds", type=int, default=None)
    q_next.add_argument("--dry-run", action="store_true")
    q_next.set_defaults(handler=_cmd_queue_next_prompt)

    q_ingest = queue_sub.add_parser("ingest", help="validate and accept atomic proposal files from an inbox")
    _add_queue_state_arguments(q_ingest)
    q_ingest.add_argument("--job", required=True)
    q_ingest.add_argument("--inbox", default=None)
    q_ingest.add_argument("--actor", default="operator")
    q_ingest.add_argument("--dry-run", action="store_true")
    q_ingest.set_defaults(handler=_cmd_queue_ingest)

    q_status = queue_sub.add_parser("status", help="show queue status, jobs, leases, and progress")
    _add_queue_state_arguments(q_status)
    q_status.add_argument("--job", default=None)
    q_status.add_argument("--source", default=None)
    q_status.set_defaults(handler=_cmd_queue_status)

    q_pause = queue_sub.add_parser("pause", help="pause a job or report an auth/usage limit")
    _add_queue_state_arguments(q_pause)
    q_pause.add_argument("--job", required=True)
    q_pause.add_argument("--reason-code", default=None)
    q_pause.add_argument("--message", default=None)
    q_pause.add_argument("--actor", default="operator")
    q_pause.add_argument("--dry-run", action="store_true")
    q_pause.set_defaults(handler=_cmd_queue_pause)

    q_resume = queue_sub.add_parser("resume", help="resume a paused job")
    _add_queue_state_arguments(q_resume)
    q_resume.add_argument("--job", required=True)
    q_resume.add_argument("--actor", default="operator")
    q_resume.add_argument("--dry-run", action="store_true")
    q_resume.set_defaults(handler=_cmd_queue_resume)

    q_retry = queue_sub.add_parser("retry", help="retry failed, retry-wait, or review-required episodes")
    _add_queue_state_arguments(q_retry)
    q_retry.add_argument("--job", required=True)
    q_retry.add_argument("--episode", default=None)
    q_retry.add_argument("--actor", default="operator")
    q_retry.add_argument("--dry-run", action="store_true")
    q_retry.set_defaults(handler=_cmd_queue_retry)

    q_cancel = queue_sub.add_parser("cancel", help="cancel a non-terminal job")
    _add_queue_state_arguments(q_cancel)
    q_cancel.add_argument("--job", required=True)
    q_cancel.add_argument("--reason", default=None)
    q_cancel.add_argument("--actor", default="operator")
    q_cancel.add_argument("--dry-run", action="store_true")
    q_cancel.set_defaults(handler=_cmd_queue_cancel)

    q_recover = queue_sub.add_parser("recover", help="recover expired leases, proposals, and temporary files")
    _add_queue_state_arguments(q_recover)
    q_recover.add_argument("--dry-run", action="store_true")
    q_recover.set_defaults(handler=_cmd_queue_recover)

    q_history = queue_sub.add_parser("history", help="show ordered job/episode history and structured errors")
    _add_queue_state_arguments(q_history)
    q_history.add_argument("--job", default=None)
    q_history.add_argument("--episode", default=None)
    q_history.add_argument("--source", default=None)
    q_history.set_defaults(handler=_cmd_queue_history)

    q_validate = queue_sub.add_parser("validate", help="validate accepted checkpoints with PRI5 classification, grounding, and duplicates")
    _add_queue_state_arguments(q_validate)
    q_validate.add_argument("--job", required=True)
    q_validate.add_argument("--claim-coverage-threshold", type=float, default=0.35)
    q_validate.add_argument("--no-duplicate-history", action="store_true")
    q_validate.set_defaults(handler=_cmd_queue_validate)

    q_coverage = queue_sub.add_parser("coverage", help="report PRI5 chunk coverage and unprocessed sections for a job")
    _add_queue_state_arguments(q_coverage)
    q_coverage.add_argument("--job", required=True)
    q_coverage.set_defaults(handler=_cmd_queue_coverage)

    q_duplicates = queue_sub.add_parser("duplicates", help="run PRI5 duplicate and conflict detection over accepted observations")
    _add_queue_state_arguments(q_duplicates)
    q_duplicates.add_argument("--job", default=None)
    q_duplicates.add_argument("--no-history", action="store_true")
    q_duplicates.set_defaults(handler=_cmd_queue_duplicates)

    q_template = queue_sub.add_parser("template", help="manage versioned research prompt templates")
    q_template_sub = q_template.add_subparsers(dest="queue_template_command", required=True)

    t_list = q_template_sub.add_parser("list", help="list prompt template versions")
    _add_queue_state_arguments(t_list)
    t_list.add_argument("--template-id", default=None)
    t_list.set_defaults(handler=_cmd_queue_template_list)

    t_show = q_template_sub.add_parser("show", help="show one prompt template version or the active one")
    _add_queue_state_arguments(t_show)
    t_show.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    t_show.add_argument("--version", type=int, default=None)
    t_show.set_defaults(handler=_cmd_queue_template_show)

    t_create = q_template_sub.add_parser("create", help="create a new prompt template version")
    _add_queue_state_arguments(t_create)
    t_create.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    t_create.add_argument("--file", required=True)
    t_create.add_argument("--actor", default="operator")
    t_create.add_argument("--notes", default=None)
    t_create.add_argument("--dry-run", action="store_true")
    t_create.set_defaults(handler=_cmd_queue_template_create)

    t_activate = q_template_sub.add_parser("activate", help="explicitly activate a prompt template version")
    _add_queue_state_arguments(t_activate)
    t_activate.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    t_activate.add_argument("--version", type=int, required=True)
    t_activate.add_argument("--actor", default="operator")
    t_activate.add_argument("--note", default=None)
    t_activate.add_argument("--confirm", action="store_true")
    t_activate.add_argument("--dry-run", action="store_true")
    t_activate.set_defaults(handler=_cmd_queue_template_activate)

    t_rollback = q_template_sub.add_parser("rollback", help="explicitly roll back to a prior prompt template version")
    _add_queue_state_arguments(t_rollback)
    t_rollback.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    t_rollback.add_argument("--to-version", type=int, default=None)
    t_rollback.add_argument("--actor", default="operator")
    t_rollback.add_argument("--note", default=None)
    t_rollback.add_argument("--confirm", action="store_true")
    t_rollback.add_argument("--dry-run", action="store_true")
    t_rollback.set_defaults(handler=_cmd_queue_template_rollback)

    t_diff = q_template_sub.add_parser("diff", help="show a unified diff between two prompt template versions")
    _add_queue_state_arguments(t_diff)
    t_diff.add_argument("--template-id", default=BASE_TEMPLATE_ID)
    t_diff.add_argument("--from-version", type=int, required=True)
    t_diff.add_argument("--to-version", type=int, required=True)
    t_diff.set_defaults(handler=_cmd_queue_template_diff)

    t_history = q_template_sub.add_parser("history", help="show prompt template revision and activation history")
    _add_queue_state_arguments(t_history)
    t_history.add_argument("--template-id", default=None)
    t_history.set_defaults(handler=_cmd_queue_template_history)

    _add_pri6_parsers(sub)

    return parser


def _add_pri6_state_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--registry", default=None)


def _add_pri6_parsers(sub: Any) -> None:
    review = sub.add_parser("review", help="PRI6 editorial review backend")
    review_sub = review.add_subparsers(dest="review_command", required=True)

    r_queue = review_sub.add_parser("queue", help="list pending or filtered review observations")
    _add_pri6_state_arguments(r_queue)
    r_queue.add_argument("--source", default=None)
    r_queue.add_argument("--episode", default=None)
    r_queue.add_argument("--scripture", default=None)
    r_queue.add_argument("--subject", default=None)
    r_queue.add_argument("--verification-status", default=None)
    r_queue.add_argument("--review-state", default=None)
    r_queue.add_argument("--pending-only", action="store_true")
    r_queue.set_defaults(handler=_cmd_review_queue)

    r_inspect = review_sub.add_parser("inspect", help="inspect one observation, its revisions, decisions, and audit")
    _add_pri6_state_arguments(r_inspect)
    r_inspect.add_argument("observation_id")
    r_inspect.add_argument("--revision", type=int, default=None)
    r_inspect.set_defaults(handler=_cmd_review_inspect)

    r_edit = review_sub.add_parser("edit", help="create an immutable observation revision from a content patch")
    _add_pri6_state_arguments(r_edit)
    r_edit.add_argument("observation_id")
    r_edit.add_argument("--reviewer", required=True)
    r_edit.add_argument("--reason", required=True)
    r_edit.add_argument("--patch-file", required=True)
    r_edit.add_argument("--notes", default="")
    r_edit.add_argument("--actor-kind", default="human")
    r_edit.set_defaults(handler=_cmd_review_edit)

    r_decide = review_sub.add_parser("decide", help="record a human editorial decision")
    _add_pri6_state_arguments(r_decide)
    r_decide.add_argument("observation_id")
    r_decide.add_argument("--decision", required=True, choices=["approved", "rejected", "changes_requested", "withheld"])
    r_decide.add_argument("--reviewer", required=True)
    r_decide.add_argument("--notes", default="")
    r_decide.add_argument("--grounding-disposition", default=None)
    r_decide.add_argument("--duplicate-disposition", default=None)
    r_decide.add_argument("--conflict-disposition", default=None)
    r_decide.add_argument("--review-label", default=None)
    r_decide.add_argument("--actor-kind", default="human")
    r_decide.set_defaults(handler=_cmd_review_decide)

    r_batch = review_sub.add_parser("batch-approve", help="approve explicitly selected observations with individual checks")
    _add_pri6_state_arguments(r_batch)
    r_batch.add_argument("observation_ids", nargs="+")
    r_batch.add_argument("--reviewer", required=True)
    r_batch.add_argument("--notes", default="")
    r_batch.add_argument("--grounding-disposition", default=None)
    r_batch.add_argument("--duplicate-disposition", default=None)
    r_batch.add_argument("--conflict-disposition", default=None)
    r_batch.add_argument("--dispositions-file", default=None)
    r_batch.add_argument("--actor-kind", default="human")
    r_batch.set_defaults(handler=_cmd_review_batch_approve)

    r_compare = review_sub.add_parser("compare", help="compare two immutable observation revisions")
    _add_pri6_state_arguments(r_compare)
    r_compare.add_argument("observation_id")
    r_compare.add_argument("from_revision", type=int)
    r_compare.add_argument("to_revision", type=int)
    r_compare.set_defaults(handler=_cmd_review_compare)

    r_history = review_sub.add_parser("history", help="export append-only review, rights, and publication audit history")
    _add_pri6_state_arguments(r_history)
    r_history.add_argument("--observation", default=None)
    r_history.add_argument("--source", default=None)
    r_history.set_defaults(handler=_cmd_review_history)

    r_quality = review_sub.add_parser("quality", help="produce a deterministic per-source quality report")
    _add_pri6_state_arguments(r_quality)
    r_quality.add_argument("--source", default=None)
    r_quality.add_argument("--job", default=None)
    r_quality.set_defaults(handler=_cmd_review_quality)

    rights = sub.add_parser("rights", help="PRI6 independent rights management")
    rights_sub = rights.add_subparsers(dest="rights_command", required=True)

    rt_show = rights_sub.add_parser("show", help="show current effective rights and append-only history")
    _add_pri6_state_arguments(rt_show)
    rt_show.add_argument("--source", required=True)
    rt_show.add_argument("--episode", default=None)
    rt_show.set_defaults(handler=_cmd_rights_show)

    rt_record = rights_sub.add_parser("record", help="record an independent rights decision")
    _add_pri6_state_arguments(rt_record)
    rt_record.add_argument("--source", default=None)
    rt_record.add_argument("--episode", default=None)
    rt_record.add_argument("--target-type", default=None, choices=["source", "episode"])
    rt_record.add_argument("--target-id", default=None)
    rt_record.add_argument("--dimension", required=True, choices=["acquisition", "processing", "quotation", "publication"])
    rt_record.add_argument("--status", required=True)
    rt_record.add_argument("--scope", dest="scope_text", required=True)
    rt_record.add_argument("--reviewer", required=True)
    rt_record.add_argument("--evidence-ref", default=None)
    rt_record.add_argument("--decided-at", default=None)
    rt_record.add_argument("--notes", default="")
    rt_record.add_argument("--attribution-requirements", default=None)
    rt_record.add_argument("--actor-kind", default="human")
    rt_record.set_defaults(handler=_cmd_rights_record)

    rt_revoke = rights_sub.add_parser("revoke", help="revoke current authorization without deleting history")
    _add_pri6_state_arguments(rt_revoke)
    rt_revoke.add_argument("--source", default=None)
    rt_revoke.add_argument("--episode", default=None)
    rt_revoke.add_argument("--target-type", default=None, choices=["source", "episode"])
    rt_revoke.add_argument("--target-id", default=None)
    rt_revoke.add_argument("--dimension", required=True, choices=["acquisition", "processing", "quotation", "publication"])
    rt_revoke.add_argument("--reviewer", required=True)
    rt_revoke.add_argument("--reason", required=True)
    rt_revoke.add_argument("--evidence-ref", default=None)
    rt_revoke.add_argument("--decided-at", default=None)
    rt_revoke.add_argument("--actor-kind", default="human")
    rt_revoke.set_defaults(handler=_cmd_rights_revoke)

    rt_history = rights_sub.add_parser("history", help="show recorded rights decisions")
    _add_pri6_state_arguments(rt_history)
    rt_history.add_argument("--source", required=True)
    rt_history.add_argument("--episode", default=None)
    rt_history.set_defaults(handler=_cmd_rights_show)

    elig = sub.add_parser("eligibility", help="PRI6 fail-closed publication eligibility checks")
    elig_sub = elig.add_subparsers(dest="eligibility_command", required=True)
    el_check = elig_sub.add_parser("check", help="check one observation with machine-readable reasons")
    _add_pri6_state_arguments(el_check)
    el_check.add_argument("observation_id")
    el_check.add_argument("--channel", default=None)
    el_check.set_defaults(handler=_cmd_eligibility_check)
    el_batch = elig_sub.add_parser("batch", help="check selected observations")
    _add_pri6_state_arguments(el_batch)
    el_batch.add_argument("observation_ids", nargs="+")
    el_batch.add_argument("--channel", default=None)
    el_batch.set_defaults(handler=_cmd_eligibility_batch)

    publish = sub.add_parser("publish", help="PRI6 deterministic publication artifact backend")
    publish_sub = publish.add_subparsers(dest="publish_command", required=True)
    p_preview = publish_sub.add_parser("preview", help="dry-run preview of the publication artifact and manifest")
    _add_pri6_state_arguments(p_preview)
    p_preview.add_argument("--source", required=True)
    p_preview.add_argument("--channel", default=None)
    p_preview.set_defaults(handler=_cmd_publish_preview)
    p_generate = publish_sub.add_parser("generate", help="generate deterministic public artifact and audit manifest")
    _add_pri6_state_arguments(p_generate)
    p_generate.add_argument("--source", required=True)
    p_generate.add_argument("--channel", default=None)
    p_generate.add_argument("--output-dir", default=None)
    p_generate.add_argument("--dry-run", action="store_true")
    p_generate.set_defaults(handler=_cmd_publish_generate)
    p_verify = publish_sub.add_parser("verify", help="verify generated output against deterministic rebuild")
    _add_pri6_state_arguments(p_verify)
    p_verify.add_argument("--source", required=True)
    p_verify.add_argument("--channel", default=None)
    p_verify.add_argument("--output-dir", default=None)
    p_verify.set_defaults(handler=_cmd_publish_verify)
    p_rollback = publish_sub.add_parser("rollback", help="restore previous atomic publication output")
    _add_pri6_state_arguments(p_rollback)
    p_rollback.add_argument("--source", required=True)
    p_rollback.add_argument("--output-dir", default=None)
    p_rollback.set_defaults(handler=_cmd_publish_rollback)


def _add_ignored_state_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--registry", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--base-dir", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--transport-fixture", default=None, help=argparse.SUPPRESS)


# ---------------------------------------------------------------------------
# PRI4 queue commands


def _queue_service(args: argparse.Namespace, *, dry_run: bool) -> PodcastQueueService:
    registry = getattr(args, "registry", None)
    return PodcastQueueService(
        getattr(args, "state_dir", None),
        root=ROOT,
        registry_path=Path(registry) if registry else None,
        dry_run=dry_run,
    )


def _queue_error_exit(exc: BaseException) -> int:
    if hasattr(exc, "as_dict"):
        error = exc.as_dict()
    else:
        error = {"code": "QUEUE_COMMAND_ERROR", "message": str(exc)}
    code = error.get("code") if isinstance(error, dict) else None
    payload = {
        "valid": False,
        "status": "blocked" if code in {"PROCESSING_NOT_AUTHORIZED", "QUEUE_JOB_PAUSED"} else "error",
        "error": error,
        "errors": [error],
    }
    _print_json(payload)
    return 2 if code in {"PROCESSING_NOT_AUTHORIZED", "QUEUE_JOB_PAUSED"} else 1


def _run_queue_command(args: argparse.Namespace, fn: Any, *, dry_run: bool | None = None) -> int:
    effective_dry = bool(getattr(args, "dry_run", False)) if dry_run is None else dry_run
    try:
        service = _queue_service(args, dry_run=effective_dry)
        payload = fn(service)
    except (QueueError, PromptTemplateError, SecurityError) as exc:
        return _queue_error_exit(exc)
    _print_json(payload)
    return 0


def _cmd_queue_init(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        if args.dry_run:
            return {"dry_run": True, "status": "planned", "writes": 0}
        return {
            "schema_version": "1.0",
            "status": "initialized",
            "schema": service.queue.schema_status(),
            "active_template": service.status()["active_template"],
        }
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_enqueue(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.enqueue_job(
            source_id=args.source,
            episode_ids=list(args.episode or []),
            registry_path=Path(args.registry) if args.registry else None,
            stage=args.stage,
            adapter=args.adapter,
            template_id=args.template_id,
            batch_size=args.batch_size,
            session_budget_minutes=args.budget_minutes,
            max_attempts=args.max_attempts,
            priority=args.priority,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_next_prompt(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.next_prompt(
            args.job,
            budget_minutes=args.budget_minutes,
            internal_cutoff_minutes=args.internal_cutoff_minutes,
            adapter=args.adapter,
            new_session=bool(args.new_session),
            lease_seconds=args.lease_seconds,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_ingest(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.ingest_proposals(
            args.job,
            inbox_dir=Path(args.inbox) if args.inbox else None,
            actor=args.actor,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_status(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.status(job_id=args.job, source_id=args.source)
    return _run_queue_command(args, run, dry_run=True)


def _cmd_queue_pause(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.pause_job(
            args.job,
            reason_code=args.reason_code,
            message=args.message,
            actor=args.actor,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_resume(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.resume_job(args.job, actor=args.actor, dry_run=bool(args.dry_run))
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_retry(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.retry_job(
            args.job,
            episode_id=args.episode,
            actor=args.actor,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_cancel(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.cancel_job(
            args.job,
            reason=args.reason,
            actor=args.actor,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_recover(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.recover(dry_run=bool(args.dry_run))
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_history(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.history(job_id=args.job, episode_id=args.episode, source_id=args.source)
    return _run_queue_command(args, run, dry_run=True)


def _pipeline_for(service: PodcastQueueService) -> ResearchExtractionPipeline:
    return ResearchExtractionPipeline(root=service.root, state_dir=service.state_root)


def _cmd_queue_validate(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return _pipeline_for(service).validate_job(
            args.job,
            claim_coverage_threshold=args.claim_coverage_threshold,
            persist_duplicate_history=not args.no_duplicate_history,
        )
    return _run_queue_command(args, run, dry_run=False)


def _cmd_queue_coverage(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return _pipeline_for(service).coverage_for_job(args.job)
    return _run_queue_command(args, run, dry_run=True)


def _cmd_queue_duplicates(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return _pipeline_for(service).detect_duplicates(
            job_id=args.job,
            persist_history=not args.no_history,
        )
    return _run_queue_command(args, run, dry_run=not args.no_history)


def _cmd_queue_template_list(args: argparse.Namespace) -> int:
    return _run_queue_command(args, lambda service: service.list_templates(args.template_id), dry_run=True)


def _cmd_queue_template_show(args: argparse.Namespace) -> int:
    return _run_queue_command(
        args,
        lambda service: service.show_template(args.template_id, version=args.version),
        dry_run=True,
    )


def _cmd_queue_template_create(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        try:
            content = Path(args.file).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise QueueError("PROMPT_TEMPLATE_CONTENT_UNSAFE", "Could not read template file.", error=type(exc).__name__) from exc
        return service.create_template_version(
            args.template_id,
            content,
            created_by=args.actor,
            notes=args.notes,
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_template_activate(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.activate_template(
            args.template_id,
            args.version,
            actor=args.actor,
            note=args.note,
            confirm=bool(args.confirm),
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_template_rollback(args: argparse.Namespace) -> int:
    def run(service: PodcastQueueService) -> dict[str, Any]:
        return service.rollback_template(
            args.template_id,
            to_version=args.to_version,
            actor=args.actor,
            note=args.note,
            confirm=bool(args.confirm),
            dry_run=bool(args.dry_run),
        )
    return _run_queue_command(args, run, dry_run=bool(args.dry_run))


def _cmd_queue_template_diff(args: argparse.Namespace) -> int:
    return _run_queue_command(
        args,
        lambda service: service.diff_template_versions(
            args.template_id,
            args.from_version,
            args.to_version,
        ),
        dry_run=True,
    )


def _cmd_queue_template_history(args: argparse.Namespace) -> int:
    return _run_queue_command(args, lambda service: service.template_history(args.template_id), dry_run=True)


def _pri6_backend(args: argparse.Namespace) -> ResearchBackend:
    registry = getattr(args, "registry", None)
    return ResearchBackend(
        root=ROOT,
        state_dir=getattr(args, "state_dir", None),
        registry_path=Path(registry) if registry else None,
    )


def _emit_pri6(args: argparse.Namespace, payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def _run_pri6_command(args: argparse.Namespace, runner: Any) -> int:
    try:
        payload = runner(_pri6_backend(args))
    except (ReviewError, RightsError, EligibilityError, PublicationError, QueueError, SecurityError) as exc:
        error = exc.as_dict() if hasattr(exc, "as_dict") else {"code": type(exc).__name__, "message": str(exc)}
        payload = {"valid": False, "status": "blocked", "error": error}
        _emit_pri6(args, payload)
        return 1
    _emit_pri6(args, payload)
    return 0


def _cmd_review_queue(args: argparse.Namespace) -> int:
    def run(backend: ResearchBackend) -> dict[str, Any]:
        if args.pending_only:
            return backend.pending_review_queue(
                source_id=args.source,
                episode_id=args.episode,
                scripture_reference=args.scripture,
                research_subject=args.subject,
                verification_status=args.verification_status,
            )
        return backend.review_queue(
            source_id=args.source,
            episode_id=args.episode,
            scripture_reference=args.scripture,
            research_subject=args.subject,
            verification_status=args.verification_status,
            review_state=args.review_state,
        )
    return _run_pri6_command(args, run)


def _cmd_review_inspect(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.inspect_observation(args.observation_id, revision=args.revision),
    )


def _cmd_review_edit(args: argparse.Namespace) -> int:
    def run(backend: ResearchBackend) -> dict[str, Any]:
        try:
            patch = _load_json(Path(args.patch_file))
        except (OSError, ValueError) as exc:
            raise ReviewError("REVIEW_EDIT_INVALID", "Could not read patch file.", error=type(exc).__name__) from exc
        return backend.edit_observation(
            args.observation_id,
            patch,
            reviewer_id=args.reviewer,
            reason=args.reason,
            notes=args.notes,
            actor_kind=args.actor_kind,
        )
    return _run_pri6_command(args, run)


def _cmd_review_decide(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.record_decision(
            args.observation_id,
            decision=args.decision,
            reviewer_id=args.reviewer,
            notes=args.notes,
            grounding_disposition=args.grounding_disposition,
            duplicate_disposition=args.duplicate_disposition,
            conflict_disposition=args.conflict_disposition,
            review_label=args.review_label,
            actor_kind=args.actor_kind,
        ),
    )


def _cmd_review_batch_approve(args: argparse.Namespace) -> int:
    def run(backend: ResearchBackend) -> dict[str, Any]:
        dispositions_by_id = None
        if args.dispositions_file:
            try:
                dispositions_by_id = _load_json(Path(args.dispositions_file))
            except (OSError, ValueError) as exc:
                raise ReviewError("REVIEW_EDIT_INVALID", "Could not read dispositions file.", error=type(exc).__name__) from exc
            if not isinstance(dispositions_by_id, dict):
                raise ReviewError("REVIEW_EDIT_INVALID", "Dispositions file must be a JSON object keyed by observation_id.")
        return backend.batch_approve(
            args.observation_ids,
            reviewer_id=args.reviewer,
            notes=args.notes,
            grounding_disposition=args.grounding_disposition,
            duplicate_disposition=args.duplicate_disposition,
            conflict_disposition=args.conflict_disposition,
            dispositions_by_id=dispositions_by_id,
            actor_kind=args.actor_kind,
        )
    return _run_pri6_command(args, run)


def _cmd_review_compare(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.compare_revisions(args.observation_id, args.from_revision, args.to_revision),
    )


def _cmd_review_history(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.audit_export(observation_id=args.observation, source_id=args.source),
    )


def _cmd_review_quality(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.quality_report(source_id=args.source, job_id=args.job),
    )


def _cmd_rights_show(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.rights_summary(args.source, episode_id=args.episode),
    )


def _cmd_rights_record(args: argparse.Namespace) -> int:
    def run(backend: ResearchBackend) -> dict[str, Any]:
        target_type = args.target_type
        target_id = args.target_id
        if target_type is None:
            if target_id is not None:
                target_type = "episode" if not target_id.startswith("source:") else "source"
            elif args.episode:
                target_type = "episode"
                target_id = args.episode
            else:
                target_type = "source"
                target_id = args.source
        elif target_id is None:
            target_id = args.episode if target_type == "episode" else args.source
        return backend.record_rights_decision(
            source_id=args.source or (target_id if target_type == "source" else None),
            target_type=target_type,
            target_id=target_id,
            dimension=args.dimension,
            status=args.status,
            scope=args.scope_text,
            evidence_ref=args.evidence_ref,
            reviewer_id=args.reviewer,
            decided_at=args.decided_at,
            notes=args.notes,
            attribution_requirements=args.attribution_requirements,
            actor_kind=args.actor_kind,
            episode_id=args.episode if target_type == "episode" else None,
        )
    return _run_pri6_command(args, run)


def _cmd_rights_revoke(args: argparse.Namespace) -> int:
    def run(backend: ResearchBackend) -> dict[str, Any]:
        target_type = args.target_type
        target_id = args.target_id
        if target_type is None:
            if target_id is not None:
                target_type = "episode" if not target_id.startswith("source:") else "source"
            elif args.episode:
                target_type = "episode"
                target_id = args.episode
            else:
                target_type = "source"
                target_id = args.source
        elif target_id is None:
            target_id = args.episode if target_type == "episode" else args.source
        return backend.revoke_rights_decision(
            source_id=args.source or (target_id if target_type == "source" else None),
            target_type=target_type,
            target_id=target_id,
            dimension=args.dimension,
            reviewer_id=args.reviewer,
            reason=args.reason,
            evidence_ref=args.evidence_ref,
            decided_at=args.decided_at,
            actor_kind=args.actor_kind,
            episode_id=args.episode if target_type == "episode" else None,
        )
    return _run_pri6_command(args, run)


def _cmd_eligibility_check(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.check_eligibility(args.observation_id, channel=args.channel),
    )


def _cmd_eligibility_batch(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.check_eligibility_batch(args.observation_ids, channel=args.channel),
    )


def _cmd_publish_preview(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.preview_publication(args.source, channel=args.channel),
    )


def _cmd_publish_generate(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.generate_publication(
            args.source,
            output_dir=args.output_dir,
            channel=args.channel,
            dry_run=args.dry_run,
        ),
    )


def _cmd_publish_verify(args: argparse.Namespace) -> int:
    result: dict[str, Any] = {}

    def run(backend: ResearchBackend) -> dict[str, Any]:
        payload = backend.verify_publication(args.source, output_dir=args.output_dir, channel=args.channel)
        result.update(payload)
        return payload

    exit_code = _run_pri6_command(args, run)
    if exit_code != 0:
        return exit_code
    return 0 if result.get("verified") else 1


def _cmd_publish_rollback(args: argparse.Namespace) -> int:
    return _run_pri6_command(
        args,
        lambda backend: backend.rollback_publication(args.source, output_dir=args.output_dir),
    )


def _add_queue_state_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--state-dir", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--base-dir", default=None, help=argparse.SUPPRESS)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
