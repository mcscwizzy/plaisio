#!/usr/bin/env python3
"""Podcast research CLI for PRI2 validation and PRI3 resumable stages.

PRI2 commands are read-only validation commands. PRI3 adds resumable discovery,
metadata verification, authorized source acquisition, transcript
normalization, status, dry-run, retry, and local temp-file recovery. PRI3 stage
commands write only to the isolated local state root; dry-run performs no
persistent writes and no network requests.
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
    run_normalization,
    run_verification,
)
from framework.research.podcasts.schema_versions import SCHEMA_VERSIONS
from framework.research.podcasts.security import SecurityError
from framework.research.podcasts.storage import StateStore, resolve_state_root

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


def _cmd_retry(args: argparse.Namespace) -> int:
    stage_map = {
        "discovery": (run_discovery, "discovery"),
        "discover": (run_discovery, "discovery"),
        "verification": (run_verification, "verification"),
        "verify-metadata": (run_verification, "verification"),
        "acquisition": (run_acquisition, "acquisition"),
        "acquire": (run_acquisition, "acquisition"),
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

    retry = sub.add_parser("retry", help="retry failed/paused stage work for one stage")
    _add_stage_arguments(retry)
    retry.add_argument(
        "--stage",
        required=True,
        choices=sorted(["discovery", "discover", "verification", "verify-metadata", "acquisition", "acquire", "normalization", "normalize"]),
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
    return parser


def _add_ignored_state_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--registry", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--base-dir", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--transport-fixture", default=None, help=argparse.SUPPRESS)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
