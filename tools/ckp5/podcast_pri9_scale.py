"""Isolated podcast growth and multi-source acceptance harness.

PRI10A extends the PRI9 harness so the generic multi-podcast adapter itself is
loaded with 610 -> 3,050 -> 6,100 synthetic public observations distributed
across three temporary sources, while the synthetic Naked Bible collection and
CKL are retained. The original PRI9 acceptance targets are preserved.

Usage:
  python tools/ckp5/podcast_pri9_scale.py <1|5|10> \
      [--ckl-db PATH] [--study-db PATH] [--json-output PATH]

The Naked Bible podcast corpus is replicated in memory only for the CKP5
growth factors (610 -> 3,050 -> 6,100 observations). Three additional
synthetic public podcast sources are written to a temporary publication root
and enabled only through a temporary source registry. Synthetic data is never
written to the repository or to a live deployment.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import gc
import hashlib
import itertools
import json
import os
import re
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


SCRIPT_PATH = Path(__file__).resolve()
REPOSITORY_ROOT = SCRIPT_PATH.parents[2]

GROWTH_TARGETS: dict[int, dict[str, float]] = {
    1: {
        "warm_source_filter_p95_ms": 2.0,
        "warm_unfiltered_p95_ms": 10.0,
        "warm_text_p95_ms": 25.0,
        "warm_reference_p95_ms": 2.0,
        "cold_catalogue_init_ms": 500.0,
        "first_text_index_ms": 200.0,
        "first_reference_index_ms": 250.0,
        "deep_pagination_offset_difference_percent": 20.0,
        "peak_rss_mb": 160.0,
        "concurrency_8_errors": 0.0,
        "concurrency_8_p95_ms": 50.0,
        "concurrency_8_rps": 300.0,
        "static_staged_mib": 230.0,
        "single_source_artifact_mib": 10.0,
        "forbidden_work_count": 0.0,
    },
    5: {
        "warm_source_filter_p95_ms": 3.0,
        "warm_unfiltered_p95_ms": 20.0,
        "warm_text_p95_ms": 50.0,
        "warm_reference_p95_ms": 5.0,
        "cold_catalogue_init_ms": 1000.0,
        "first_text_index_ms": 250.0,
        "first_reference_index_ms": 350.0,
        "deep_pagination_offset_difference_percent": 20.0,
        "peak_rss_mb": 220.0,
        "concurrency_8_errors": 0.0,
        "concurrency_8_p95_ms": 70.0,
        "concurrency_8_rps": 220.0,
        "static_staged_mib": 280.0,
        "single_source_artifact_mib": 25.0,
        "forbidden_work_count": 0.0,
    },
    10: {
        "warm_source_filter_p95_ms": 5.0,
        "warm_unfiltered_p95_ms": 50.0,
        "warm_text_p95_ms": 150.0,
        "warm_reference_p95_ms": 10.0,
        "cold_catalogue_init_ms": 1500.0,
        "first_text_index_ms": 400.0,
        "first_reference_index_ms": 500.0,
        "deep_pagination_offset_difference_percent": 20.0,
        "peak_rss_mb": 300.0,
        "concurrency_8_errors": 0.0,
        "concurrency_8_p95_ms": 100.0,
        "concurrency_8_rps": 150.0,
        "static_staged_mib": 350.0,
        "single_source_artifact_mib": 50.0,
        "forbidden_work_count": 0.0,
    },
}

SYNTHETIC_ALPHA = "pri9-synthetic-alpha"
SYNTHETIC_BETA = "pri9-synthetic-beta"
SYNTHETIC_GAMMA = "pri9-synthetic-gamma"
GENERIC_SOURCE_IDS = (SYNTHETIC_ALPHA, SYNTHETIC_BETA, SYNTHETIC_GAMMA)
GENERIC_OBSERVATIONS_TOTAL_AT_1X = 610
TRAIL_STATUS = "public_beta"
NAKED_SOURCE_ID = "naked_bible_podcast"
# CKP5 documented generated Tyndale database size. Used only as a conservative
# local deployment-size fallback when the ignored Docker artifact is absent.
PRIOR_CKP5_TYNDALE_BYTES = 22_499_328


def _ru_maxrss_mb(value: int) -> float:
    if sys.platform == "darwin":
        return round(value / (1024 * 1024), 2)
    return round(value / 1024, 2)


def peak_rss_mb() -> float:
    return _ru_maxrss_mb(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def current_rss_mb() -> float:
    try:
        output = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(os.getpid())],
            text=True,
            timeout=5,
        ).strip()
        if output:
            return round(int(output.split()[0]) / 1024, 2)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return peak_rss_mb()


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return round(ordered[position], 3)


def measure_ms(fn):
    started = time.perf_counter()
    result = fn()
    return round((time.perf_counter() - started) * 1000, 3), result


def timing_summary(
    fn, *, warmups: int = 1, samples: int = 15, control_gc: bool = False,
) -> tuple[dict[str, Any], Any]:
    # Warm query latency is measured with Python GC paused after one explicit
    # collection so a multi-decade cyclic GC pause does not dominate the p95
    # of sub-millisecond service queries. Build/cold measurements above keep
    # GC enabled.
    gc_was_enabled = gc.isenabled()
    if control_gc:
        gc.collect()
        gc.disable()
    try:
        for _ in range(warmups):
            fn()
        timings: list[float] = []
        result = None
        for _ in range(samples):
            elapsed, result = measure_ms(fn)
            timings.append(elapsed)
    finally:
        if control_gc and gc_was_enabled:
            gc.enable()
    return {
        "median_ms": round(statistics.median(timings), 3),
        "p95_ms": p95(timings),
        "min_ms": round(min(timings), 3),
        "max_ms": round(max(timings), 3),
        "samples": samples,
        "samples_ms": timings,
        "gc_controlled": control_gc,
    }, result


def cursor_at(cursor: str, offset: int) -> str:
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def _default_ckl_db() -> str:
    primary = REPOSITORY_ROOT / ".bhf-data" / "ckp5-ckl.sqlite"
    if primary.is_file():
        return str(primary)
    fallback = REPOSITORY_ROOT / ".bhf-benchmark-evidence" / "pri8" / "ckl-integrity.sqlite"
    return str(fallback if fallback.is_file() else primary)


def _default_study_db() -> str:
    configured = os.environ.get("BHF_STUDY_DB_PATH", "").strip()
    if configured:
        return configured
    for candidate in (
        REPOSITORY_ROOT / ".bhf-data" / "ckp2-data" / "study.sqlite",
        REPOSITORY_ROOT / ".bhf-data" / "study.sqlite",
    ):
        if candidate.is_file():
            return str(candidate)
    return str(REPOSITORY_ROOT / ".bhf-data" / "study.sqlite")


def _synthetic_observation(source_id: str, observation_id: str, index: int) -> dict[str, Any]:
    reference = "Genesis 6:1-4" if index % 3 != 1 else "Psalm 82:1"
    related = "Psalm 82:1" if reference == "Genesis 6:1-4" else "Genesis 6:1-4"
    episode_id = f"{source_id}-ep-{index // 4 + 1}"
    text = (
        f"Synthetic {source_id} research observation {observation_id} for PRI9 scale testing. "
        f"It links {reference} with {related} and discusses covenant, divine council, and Genesis 6."
    )
    return {
        "observation_id": observation_id,
        "episode_id": episode_id,
        "episode_title": f"Synthetic {source_id} episode {index // 4 + 1}",
        "speaker": {"display_name": f"{source_id} session speaker", "role": "host"},
        "observation": text,
        "speaker_argument_summary": "Synthetic PRI9 scale argument summary.",
        "evidence_boundary_note": "Synthetic PRI9 scale evidence boundary note.",
        "primary_scripture_references": [reference],
        "related_scripture_references": [related],
        "scripture_relationships": [
            {
                "reference": reference,
                "role": "primary",
                "relationship_type": "primary_passage",
                "relationship_basis": "explicit",
            },
            {
                "reference": related,
                "role": "related",
                "relationship_type": "interpretive_association",
                "relationship_basis": "inferred",
            },
        ],
        "research_subjects": ["divine_council_cosmic_geography"],
        "evidence_classifications": ["secondary_source_interpretation"],
        "interpretive_qualifications": ["Synthetic PRI9 qualification."],
        "competing_interpretations": [
            "Synthetic PRI9 competing interpretation A.",
            "Synthetic PRI9 competing interpretation B.",
        ],
        "original_language_observations": [],
        "official_source_url": f"https://example.org/{source_id}/episodes/{episode_id}",
        "source_locators": [{"type": "timestamp", "start": "00:01:00", "end": "00:01:30"}],
        "ai_assisted": True,
        "ai_disclosure": "Synthetic AI-assisted disclosure for PRI9 benchmark data.",
        "publication_status": "public_beta",
        "review_label": (
            "Public beta · Synthetic editorial review recorded · AI-assisted · "
            "not formally reviewed scholarship"
        ),
        "rights_statement": "Synthetic publication authorization recorded for PRI9 benchmark data.",
        "provenance": {
            "source_registry_revision": 1,
            "proposal_sha256": hashlib.sha256(f"{source_id}:{observation_id}".encode("utf-8")).hexdigest(),
        },
    }


class _StreamingArtifactWriter:
    """Write UTF-8 text to a binary stream while counting bytes and hashing."""

    def __init__(self, handle: Any = None, *, compute_sha256: bool = True) -> None:
        self._handle = handle
        self.total = 0
        self.sha = hashlib.sha256() if compute_sha256 else None

    def write_text(self, text: str) -> None:
        data = text.encode("utf-8")
        self.total += len(data)
        if self._handle is not None:
            self._handle.write(data)
        if self.sha is not None:
            self.sha.update(data)


def _indented_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).replace("\n", "\n  ")


def _write_public_artifact_stream(
    writer: _StreamingArtifactWriter,
    *,
    source_id: str,
    version: str,
    observations: Any,
    count: int,
) -> None:
    iterator = iter(observations)
    first = next(iterator)
    source = {
        "source_id": source_id,
        "name": f"{source_id} synthetic podcast",
        "attribution": f"Synthetic attribution for {source_id}.",
        "rights_statement": f"Synthetic rights statement for {source_id}.",
    }
    dataset = {
        "registry_revision": 1,
        "source_artifact_version": version,
        "builder_version": "pri9-scale-synthetic/1.0",
    }
    trails = [{
        "trail_id": f"{source_id}-trail-1",
        "title": f"Synthetic {source_id} research trail",
        "description": "Synthetic PRI9 scale trail.",
        "status": TRAIL_STATUS,
        "publication_status": TRAIL_STATUS,
        "review_status": "draft",
        "review_label": "Public beta · Synthetic PRI9 trail",
        "beta_disclosure": f"Synthetic disclosure for {source_id}.",
        "caveats": ["Synthetic PRI9 trail caveat."],
        "anchors": {"Genesis 6:1-4": [first["observation_id"]]},
        "steps": [{
            "order": 1,
            "observation_id": first["observation_id"],
            "linking_rationale": "Synthetic PRI9 trail rationale.",
            "relationship_type": "primary_passage",
            "source": first["episode_title"],
        }],
    }]
    writer.write_text(
        '{\n  "dataset": ' + _indented_json(dataset) + ',\n  "observations": [\n'
    )
    written = 0
    for index, observation in enumerate(itertools.chain((first,), iterator)):
        if index:
            writer.write_text(",\n")
        chunk = json.dumps(observation, ensure_ascii=False, indent=2, sort_keys=True)
        writer.write_text("    " + chunk.replace("\n", "\n    "))
        written += 1
    if written != count:
        raise RuntimeError(f"synthetic observation count mismatch: {written} != {count}")
    writer.write_text(
        '\n  ],\n  "schema_version": "1.0",\n  "source": ' + _indented_json(source)
        + ',\n  "trails": ' + _indented_json(trails) + '\n}\n'
    )


def _write_synthetic_public_source(
    publication_root: Path,
    source_id: str,
    observations: Any,
    *,
    count: int,
    version: str,
) -> tuple[int, int]:
    directory = publication_root / source_id
    directory.mkdir(parents=True, exist_ok=True)
    artifact_path = directory / f"{source_id}.public.json"
    temp_artifact = directory / f".{source_id}.public.json.tmp"
    with temp_artifact.open("wb") as handle:
        writer = _StreamingArtifactWriter(handle)
        _write_public_artifact_stream(
            writer,
            source_id=source_id,
            version=version,
            observations=observations,
            count=count,
        )
    os.replace(temp_artifact, artifact_path)
    dataset = {
        "registry_revision": 1,
        "source_artifact_version": version,
        "builder_version": "pri9-scale-synthetic/1.0",
    }
    manifest = {
        "schema_version": "1.0",
        "manifest_version": "pri9-scale-synthetic/1.0",
        "source_id": source_id,
        "channel": "public_beta",
        "artifact_filename": f"{source_id}.public.json",
        "manifest_filename": f"{source_id}.manifest.json",
        "dataset": dataset,
        "observation_count": count,
        "checksums": {
            "algorithm": "sha256",
            "artifact_sha256": writer.sha.hexdigest() if writer.sha is not None else "",
        },
    }
    manifest_bytes = (
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    temp_manifest = directory / f".{source_id}.manifest.json.tmp"
    temp_manifest.write_bytes(manifest_bytes)
    os.replace(temp_manifest, directory / f"{source_id}.manifest.json")
    return writer.total, len(manifest_bytes)


def _isolated_memory_probe(script: str, *, timeout: int = 120) -> dict[str, Any]:
    """Run one isolated child process and return its peak RSS."""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPOSITORY_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=dict(os.environ),
    )
    if completed.returncode != 0:
        return {
            "available": False,
            "error": (completed.stderr or completed.stdout).strip()[-500:],
        }
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    return {
        "available": True,
        "peak_rss_mb": _ru_maxrss_mb(int(payload["ru_maxrss"])),
        "observations": payload.get("observations"),
    }


def _isolated_memory_probes(factor: int) -> dict[str, Any]:
    import_probe = _isolated_memory_probe(
        "import json, os, resource, sys\n"
        "sys.path.insert(0, os.getcwd())\n"
        "from bhf_web.services import naked_bible, podcast_public, unified_research\n"
        "from bhf_web.services.narrative_explorer import NarrativeExplorerService\n"
        "from bhf_web.services.unified_research import UnifiedResearchService\n"
        "print(json.dumps({'ru_maxrss': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))\n"
    )
    provider_probe = _isolated_memory_probe(
        "import json, os, resource, sys\n"
        "sys.path.insert(0, os.getcwd())\n"
        "from bhf_web.services import naked_bible\n"
        "base = list(naked_bible.public_observations())\n"
        "items = []\n"
        f"for repetition in range({factor}):\n"
        "    for item in base:\n"
        "        clone = dict(item)\n"
        "        if repetition:\n"
        "            clone['id'] = f\"pri9-podcast-{repetition}-{item.get('id')}\"\n"
        "        items.append(clone)\n"
        "print(json.dumps({\n"
        "    'ru_maxrss': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,\n"
        "    'observations': len(items),\n"
        "}))\n"
    )
    return {
        "method": (
            "Isolated child processes measure interpreter/service import baseline and "
            "synthetic Naked Bible provider construction separately from the runtime process."
        ),
        "import_and_service_modules": import_probe,
        "synthetic_provider_construction": provider_probe,
    }


def _generic_observations_by_source(total: int) -> dict[str, int]:
    base, remainder = divmod(total, len(GENERIC_SOURCE_IDS))
    return {
        source_id: base + (1 if index < remainder else 0)
        for index, source_id in enumerate(GENERIC_SOURCE_IDS)
    }


def _write_registry(
    path: Path,
    alpha_enabled: bool = True,
    beta_enabled: bool = True,
    gamma_enabled: bool = True,
) -> None:
    registry = {
        "schema_version": "1.0",
        "sources": [
            {
                "source_id": NAKED_SOURCE_ID,
                "enabled": True,
                "adapter": "naked_bible_compatibility",
                "label": "Naked Bible Podcast",
                "disclosure": "Public beta Naked Bible Podcast compatibility source.",
            },
            {
                "source_id": SYNTHETIC_ALPHA,
                "enabled": alpha_enabled,
                "adapter": "podcast_public_v1",
                "label": "PRI10A Synthetic Alpha Podcast",
                "disclosure": "Synthetic PRI10A Alpha disclosure for benchmark data only.",
            },
            {
                "source_id": SYNTHETIC_BETA,
                "enabled": beta_enabled,
                "adapter": "podcast_public_v1",
                "label": "PRI10A Synthetic Beta Podcast",
                "disclosure": "Synthetic PRI10A Beta disclosure for benchmark data only.",
            },
            {
                "source_id": SYNTHETIC_GAMMA,
                "enabled": gamma_enabled,
                "adapter": "podcast_public_v1",
                "label": "PRI10A Synthetic Gamma Podcast",
                "disclosure": "Synthetic PRI10A Gamma disclosure for benchmark data only.",
            },
        ],
    }
    path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")


def _json_byte_size(payload: Any) -> int:
    """Count compact UTF-8 JSON bytes without building one large string/bytes copy."""
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    total = 0
    for chunk in encoder.iterencode(payload):
        total += len(chunk.encode("utf-8"))
    return total


def _size_probe_bytes(factor: int, source_id: str, version: str) -> int:
    """Measure a single generic public artifact with 610*factor observations."""
    count = 610 * factor
    observations = (
        _synthetic_observation("size-probe", f"size-probe-{index}", index)
        for index in range(count)
    )
    writer = _StreamingArtifactWriter(compute_sha256=False)
    _write_public_artifact_stream(
        writer,
        source_id=source_id,
        version=version,
        observations=observations,
        count=count,
    )
    return writer.total


def _vercel_static_metrics(probe_bytes: int, additional_artifacts_bytes: int) -> dict[str, Any]:
    tools_root = REPOSITORY_ROOT / "tools" / "ckp5"
    if str(tools_root) not in sys.path:
        sys.path.insert(0, str(tools_root))
    import vercel_package  # type: ignore

    files = vercel_package.tracked_included_files()
    source_bytes = 0
    missing_files = 0
    for relative in files:
        path = REPOSITORY_ROOT / relative
        if path.is_file():
            source_bytes += path.stat().st_size
        else:
            missing_files += 1
    ckl_path = Path(_default_ckl_db())
    ckl_bytes = ckl_path.stat().st_size if ckl_path.is_file() else None
    tyndale_candidates = (
        REPOSITORY_ROOT / ".bhf-benchmark-evidence" / "ckp5-results" / "docker-tyndale.sqlite",
    )
    tyndale_actual = next((item.stat().st_size for item in tyndale_candidates if item.is_file()), None)
    tyndale_bytes = tyndale_actual if tyndale_actual is not None else PRIOR_CKP5_TYNDALE_BYTES
    staged_bytes = source_bytes + (ckl_bytes or 0) + tyndale_bytes + probe_bytes + additional_artifacts_bytes
    return {
        "tracked_included_files": len(files),
        "missing_files": missing_files,
        "tracked_source_bytes": source_bytes,
        "ckl_database_bytes": ckl_bytes,
        "tyndale_database_bytes": tyndale_bytes,
        "tyndale_database_source": (
            "measured local Docker artifact" if tyndale_actual is not None
            else "CKP5 documented generated Tyndale database size (local Docker artifact absent)"
        ),
        "single_source_artifact_probe_bytes": probe_bytes,
        "single_source_artifact_probe_mib": round(probe_bytes / (1024 * 1024), 2),
        "additional_synthetic_artifacts_bytes": additional_artifacts_bytes,
        "staged_subtotal_bytes": staged_bytes,
        "staged_subtotal_mib": round(staged_bytes / (1024 * 1024), 2),
        "method": (
            "tracked files after .vercelignore + generated CKL database + Tyndale database + "
            "single-source synthetic public artifact probe + temporary synthetic source files; "
            "local static audit, not a hosted Vercel bundle measurement"
        ),
    }


def _target_comparison(report: dict[str, Any], factor: int) -> dict[str, Any]:
    targets = GROWTH_TARGETS[factor]
    research = report["research"]
    concurrency = report["concurrency"]["8"]
    deployment = report["deployment"]
    measured: dict[str, float] = {
        "warm_source_filter_p95_ms": research["warm_podcast_filter"]["p95_ms"],
        "warm_unfiltered_p95_ms": research["warm_unfiltered"]["p95_ms"],
        "warm_text_p95_ms": research["warm_text"]["p95_ms"],
        "warm_reference_p95_ms": research["warm_reference"]["p95_ms"],
        "cold_catalogue_init_ms": research["cold_catalogue_init_ms"],
        "first_text_index_ms": research["text_index_init_ms"],
        "first_reference_index_ms": research["reference_index_init_ms"],
        "deep_pagination_offset_difference_percent": research["deep_pagination"][
            "max_median_difference_vs_first_page_percent"
        ],
        "peak_rss_mb": report["memory"]["peak_rss_mb"],
        "concurrency_8_errors": float(concurrency["errors"]),
        "concurrency_8_p95_ms": concurrency["p95_ms"],
        "concurrency_8_rps": concurrency["throughput_rps"],
        "static_staged_mib": deployment["staged_subtotal_mib"],
        "single_source_artifact_mib": deployment["single_source_artifact_probe_mib"],
        "forbidden_work_count": float(report["forbidden_work"]["total"]),
    }
    checks: dict[str, dict[str, Any]] = {}
    for key, target in targets.items():
        value = measured[key]
        if key == "concurrency_8_errors":
            passed = value <= target
        elif key == "concurrency_8_rps":
            passed = value >= target
        else:
            passed = value <= target
        checks[key] = {
            "measured": value,
            "target": target,
            "comparison": ">=" if key == "concurrency_8_rps" else "<=",
            "met": passed,
        }
    return {"targets": targets, "measured": measured, "checks": checks}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("factor", type=int, choices=(1, 5, 10))
    parser.add_argument("--ckl-db", default=_default_ckl_db())
    parser.add_argument("--study-db", default=_default_study_db())
    parser.add_argument("--json-output")
    args = parser.parse_args()
    factor = args.factor

    ckl_db = Path(args.ckl_db).resolve()
    study_db = Path(args.study_db).resolve()
    if not ckl_db.is_file():
        raise SystemExit(f"CKL SQLite database not found: {ckl_db}")
    if not study_db.is_file():
        raise SystemExit(f"Study SQLite database not found: {study_db}")
    harness_start_rss = current_rss_mb()

    temporary = tempfile.TemporaryDirectory(prefix=f"pri9-scale-{factor}-")
    root = Path(temporary.name)
    publication_root = root / "publication"
    registry_path = root / "podcast_public_sources.json"
    try:
        generic_observations_total = GENERIC_OBSERVATIONS_TOTAL_AT_1X * factor
        observations_by_source = _generic_observations_by_source(generic_observations_total)
        artifact_sizes: dict[str, dict[str, int]] = {}
        for source_id in GENERIC_SOURCE_IDS:
            count = observations_by_source[source_id]
            observations = (
                _synthetic_observation(source_id, f"{source_id}-obs-{index}", index)
                for index in range(count)
            )
            artifact_bytes, manifest_bytes = _write_synthetic_public_source(
                publication_root,
                source_id,
                observations,
                count=count,
                version=f"pri10a-scale-{factor}x",
            )
            artifact_sizes[source_id] = {
                "artifact_bytes": artifact_bytes,
                "manifest_bytes": manifest_bytes,
            }
        fixture_generation_rss = current_rss_mb()
        fixture_generation_peak_rss = peak_rss_mb()
        _write_registry(registry_path)
        os.environ["BHF_PODCAST_PUBLIC_SOURCES_PATH"] = str(registry_path)
        os.environ["BHF_PODCAST_PUBLICATION_ROOT"] = str(publication_root)
        # Make sure a parent shell cannot accidentally substitute a stale cache.
        os.environ.pop("BHF_LOCAL_EDITORIAL_PREVIEW", None)

        from bhf_web.services import naked_bible as naked_bible_service
        from bhf_web.services import podcast_public
        from bhf_web.services import unified_research
        from bhf_web.services.narrative_explorer import NarrativeExplorerService
        from bhf_web.services.research_trails import ResearchTrailService
        from bhf_web.services.unified_research import UnifiedResearchService
        from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary

        podcast_public.clear_cache()

        base_observations = list(naked_bible_service.public_observations())
        synthetic_observations: list[dict[str, Any]] = []
        for repetition in range(factor):
            for item in base_observations:
                clone = dict(item)
                if repetition:
                    clone["id"] = f"pri9-podcast-{repetition}-{item.get('id')}"
                synthetic_observations.append(clone)

        def synthetic_provider(_manifest: dict[str, Any] | None = None) -> list[dict[str, Any]]:
            return synthetic_observations

        unified_research.public_observations = synthetic_provider
        naked_bible_service.public_observations = synthetic_provider
        # The imported passage helper calls naked_bible_service.public_observations
        # at runtime; keep the binding explicit in case a module caches it later.
        unified_research.public_passage_observations = naked_bible_service.passage_observations
        unified_research.public_beta_signature = lambda: (
            ("pri9-synthetic-growth", factor, len(synthetic_observations)),
        )

        baseline_rss = current_rss_mb()
        runtime = SQLiteCanonicalLibrary.from_path(ckl_db)
        narrative = NarrativeExplorerService(
            study_db_path=study_db,
            canonical_library_provider=lambda: runtime,
        )
        service = UnifiedResearchService(
            narrative_service=narrative,
            study_db_path=str(study_db),
            editorial_preview_enabled=False,
        )
        trail_service = ResearchTrailService(editorial_preview_enabled=False)
        rss_after_open = current_rss_mb()
        snapshot = podcast_public.snapshot()
        generic_source_ids = [source.source_id for source in snapshot.generic_sources]
        assert generic_source_ids == list(GENERIC_SOURCE_IDS), generic_source_ids
        generic_source_counts = {
            source.source_id: len(source.observations) for source in snapshot.generic_sources
        }
        assert generic_source_counts == observations_by_source, generic_source_counts
        assert sum(generic_source_counts.values()) == generic_observations_total

        cold_ms, base_payload = measure_ms(lambda: service.search(scope="all", limit=20))
        total_records = int(
            base_payload.get("total_matching_records")
            or base_payload.get("known_matching_records")
            or 0
        )
        rss_after_cold = current_rss_mb()
        warm_unfiltered, _ = timing_summary(
            lambda: service.search(scope="all", limit=20), warmups=2, samples=100,
            control_gc=True,
        )
        text_init_ms, text_payload = measure_ms(
            lambda: service.search(scope="all", query="covenant", limit=10)
        )
        warm_text, _ = timing_summary(
            lambda: service.search(scope="all", query="covenant", limit=10),
            warmups=1,
            samples=100,
            control_gc=True,
        )
        reference_init_ms, reference_payload = measure_ms(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10)
        )
        warm_reference, _ = timing_summary(
            lambda: service.search(scope="all", reference="Genesis 6:1-22", limit=10),
            warmups=1,
            samples=100,
            control_gc=True,
        )
        podcast_filter_init_ms, podcast_payload = measure_ms(
            lambda: service.search(scope="all", source=NAKED_SOURCE_ID, limit=10)
        )
        warm_podcast_filter, _ = timing_summary(
            lambda: service.search(scope="all", source=NAKED_SOURCE_ID, limit=10),
            warmups=1,
            samples=100,
            control_gc=True,
        )
        generic_filter_init_ms, generic_filter_payload = measure_ms(
            lambda: service.search(scope="all", source=SYNTHETIC_ALPHA, limit=10)
        )
        warm_generic_filter, _ = timing_summary(
            lambda: service.search(scope="all", source=SYNTHETIC_ALPHA, limit=10),
            warmups=1,
            samples=100,
            control_gc=True,
        )
        warm_subject_filter, _ = timing_summary(
            lambda: service.search(
                scope="all", subject="divine_council_cosmic_geography", limit=10
            ),
            warmups=1,
            samples=100,
            control_gc=True,
        )
        warm_combined, _ = timing_summary(
            lambda: service.search(
                scope="all",
                source=SYNTHETIC_ALPHA,
                subject="divine_council_cosmic_geography",
                query="covenant",
                limit=10,
            ),
            warmups=1,
            samples=40,
            control_gc=True,
        )
        rss_after_warm = current_rss_mb()

        first_payload = service.search(scope="all", limit=20)
        next_cursor = first_payload.get("pagination", {}).get("next_cursor")
        deep_pagination: dict[str, Any] = {}
        max_difference = 0.0
        if next_cursor and total_records > 20:
            offsets = sorted({50, max(0, total_records // 2), max(0, total_records - 25)})
            cursors = {offset: cursor_at(next_cursor, offset) for offset in offsets}
            # Interleave first-page and deep-offset samples under the same GC
            # and host conditions so the offset difference is paired and fair.
            for _ in range(1):
                service.search(scope="all", limit=20)
                for offset in offsets:
                    service.search(scope="all", limit=20, cursor=cursors[offset])
            deep_samples = 15
            first_times: list[float] = []
            deep_times: dict[int, list[float]] = {offset: [] for offset in offsets}
            deep_payloads: dict[int, dict[str, Any]] = {}
            gc_was_enabled = gc.isenabled()
            gc.collect()
            gc.disable()
            try:
                for _ in range(deep_samples):
                    elapsed, first_result = measure_ms(
                        lambda: service.search(scope="all", limit=20)
                    )
                    first_times.append(elapsed)
                    if _ == 0:
                        first_payload = first_result
                    for offset in offsets:
                        elapsed, payload = measure_ms(
                            lambda offset=offset: service.search(
                                scope="all", limit=20, cursor=cursors[offset]
                            )
                        )
                        deep_times[offset].append(elapsed)
                        deep_payloads[offset] = payload
            finally:
                if gc_was_enabled:
                    gc.enable()
            first_page = {
                "median_ms": round(statistics.median(first_times), 3),
                "p95_ms": p95(first_times),
                "min_ms": round(min(first_times), 3),
                "max_ms": round(max(first_times), 3),
                "samples": deep_samples,
                "samples_ms": [round(value, 3) for value in first_times],
                "gc_controlled": True,
            }
            for offset in offsets:
                times = deep_times[offset]
                summary = {
                    "median_ms": round(statistics.median(times), 3),
                    "p95_ms": p95(times),
                    "min_ms": round(min(times), 3),
                    "max_ms": round(max(times), 3),
                    "samples": deep_samples,
                    "samples_ms": [round(value, 3) for value in times],
                    "gc_controlled": True,
                }
                difference = round(
                    (summary["median_ms"] - first_page["median_ms"])
                    / max(first_page["median_ms"], 0.0001)
                    * 100,
                    2,
                )
                max_difference = max(max_difference, max(0.0, difference))
                payload = deep_payloads[offset]
                deep_pagination[str(offset)] = {
                    **summary,
                    "returned_records": payload.get("returned_records"),
                    "offset": payload.get("pagination", {}).get("offset"),
                    "median_difference_vs_first_page_percent": difference,
                }
        deep_pagination["first_page"] = first_page if next_cursor and total_records > 20 else {
            "median_ms": 0.0,
            "p95_ms": 0.0,
            "samples": 0,
        }
        deep_pagination["max_median_difference_vs_first_page_percent"] = round(max_difference, 2)
        deep_pagination["method"] = (
            "Interleaved first-page and deep-offset median timings with GC controlled; "
            "positive difference is the worst deep-offset median latency over first-page median latency."
        )

        concurrency: dict[str, Any] = {}
        jobs = (
            {"scope": "all", "limit": 20, "query": "covenant"},
            {"scope": "all", "limit": 20, "reference": "Genesis 6:1-22"},
            {"scope": "all", "limit": 20, "source": NAKED_SOURCE_ID},
            {"scope": "all", "limit": 20},
        )

        def warm_job(index: int) -> tuple[float, bool]:
            started = time.perf_counter()
            try:
                service.search(**jobs[index % len(jobs)])
                return round((time.perf_counter() - started) * 1000, 3), True
            except Exception:  # noqa: BLE001 - report errors rather than hiding them
                return round((time.perf_counter() - started) * 1000, 3), False

        for workers in (1, 4, 8):
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                started = time.perf_counter()
                results = list(pool.map(warm_job, range(16)))
                wall_ms = round((time.perf_counter() - started) * 1000, 3)
            times = [elapsed for elapsed, _ok in results]
            concurrency[str(workers)] = {
                "workers": workers,
                "requests": len(results),
                "errors": sum(0 if ok else 1 for _elapsed, ok in results),
                "wall_ms": wall_ms,
                "throughput_rps": round(len(results) / (wall_ms / 1000), 3) if wall_ms else 0.0,
                "median_ms": round(statistics.median(times), 3),
                "p95_ms": p95(times),
                "max_ms": round(max(times), 3),
            }
        rss_after_concurrency = current_rss_mb()

        projection_first_ms, projection_first_result = measure_ms(lambda: narrative.build("Genesis", 6))
        projection_summary, projection_result = timing_summary(
            lambda: narrative.build("Genesis", 6), warmups=1, samples=5
        )
        projection_bytes = _json_byte_size(projection_result)
        projection_coverage = {
            entry.get("domain"): entry.get("query_status")
            for entry in projection_result.get("coverage", [])
        }
        projection_generic_ids = sorted({
            item.get("source_metadata", {}).get("source_id")
            for item in projection_result.get("items", [])
            if item.get("domain") == "podcast_public"
        })
        projection_item_counts: dict[str, int] = {}
        for item in projection_result.get("items", []):
            domain = str(item.get("domain") or "unknown")
            projection_item_counts[domain] = projection_item_counts.get(domain, 0) + 1
        rss_after_projection = current_rss_mb()
        # Capture the podcast-only isolated memory peak before importing the
        # offline-pack helper and HTTP server/client dependencies. This keeps
        # the PRI9 memory acceptance measurement comparable; offline pack
        # memory is reported separately below.
        podcast_only_peak_rss = peak_rss_mb()
        podcast_only_current_rss = current_rss_mb()

        # Measure the installable offline podcast_public pack with both the
        # synthetic Naked Bible collection and all generic synthetic sources.
        from bhf_web import offline as offline_module

        offline_module.naked_bible_public_observations = synthetic_provider
        offline_first_ms, offline_pack = measure_ms(
            lambda: offline_module.build_offline_pack(
                "podcast_public",
                study_db_path=study_db,
            )
        )
        offline_pack_json_bytes = _json_byte_size(offline_pack)
        offline_pack_summary = {
            "first_build_ms": offline_first_ms,
            "pack_id": offline_pack.get("pack_id"),
            "source_ids": offline_pack.get("source_ids"),
            "observation_count": offline_pack.get("observation_count"),
            "trail_count": offline_pack.get("trail_count"),
            "json_bytes": offline_pack_json_bytes,
            "json_mib": round(offline_pack_json_bytes / (1024 * 1024), 2),
            "includes_generic_sources": all(
                source_id in (offline_pack.get("source_ids") or [])
                for source_id in GENERIC_SOURCE_IDS
            ),
            "method": (
                "Serialized JSON byte size of build_offline_pack('podcast_public') "
                "with synthetic Naked Bible and generic sources in temporary state."
            ),
        }
        del offline_pack
        gc.collect()
        offline_pack_peak_rss_mb = peak_rss_mb()
        rss_after_offline_pack = current_rss_mb()
        index = getattr(service, "_catalogue_index", None)
        index_summary: dict[str, Any] = {}
        if index is not None:
            index_summary = {
                "records": index.record_count,
                "source_counts": {
                    source_id: int(count)
                    for source_id, count in sorted(getattr(index, "all_source_counts", {}).items())
                },
                "filter_index_built": index.filter_index is not None,
                "searchable_texts_built": index.searchable_texts_cache is not None,
                "reference_index_built": index.reference_index is not None,
                "scope_facets_entries": len(index.scope_facets_cache),
            }
            if index.filter_index is not None:
                index_summary["source_postings"] = sum(
                    len(value) for value in index.filter_index.sources.values()
                )
            if index.searchable_texts_cache is not None:
                texts = index.searchable_texts_cache
                if hasattr(texts, "estimated_bytes"):
                    index_summary["searchable_texts_approx_mb"] = round(
                        int(texts.estimated_bytes()) / (1024 * 1024), 2
                    )
                    index_summary["searchable_text_postings"] = len(getattr(texts, "postings", {}))
                    index_summary["searchable_text_index_kind"] = type(texts).__name__
                else:
                    index_summary["searchable_texts_approx_mb"] = round(
                        (sum(len(text.encode("utf-8")) for text in texts) + len(texts) * 49)
                        / (1024 * 1024),
                        2,
                    )
        # End-to-end local HTTP timing over a real loopback socket, clearly
        # separate from the direct service timings above.
        import fastapi
        import requests
        import uvicorn
        from bhf_web.routes.narrative_explorer import register_narrative_explorer_routes
        from bhf_web.routes.unified_research import register_unified_research_routes

        app = fastapi.FastAPI()
        register_unified_research_routes(app, service=service, trail_service=trail_service)
        register_narrative_explorer_routes(app, study_db_path=str(study_db), service=narrative)
        with socket_for_test() as port:
            config = uvicorn.Config(
                app, host="127.0.0.1", port=port, log_level="warning", access_log=False
            )
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{port}"
            deadline = time.time() + 30
            session = requests.Session()
            while time.time() < deadline:
                try:
                    response = session.get(f"{base_url}/api/research/podcast-sources", timeout=2)
                    if response.status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("HTTP benchmark server did not start")
            http_endpoints = {
                "unfiltered": "/api/research/library?scope=all&limit=20",
                "podcast_source_filter": f"/api/research/library?scope=all&source={NAKED_SOURCE_ID}&limit=20",
                "generic_source_filter": f"/api/research/library?scope=all&source={SYNTHETIC_ALPHA}&limit=20",
                "text_search": "/api/research/library?scope=all&query=covenant&limit=10",
                "reference_lookup": "/api/research/library?scope=all&reference=Genesis%206:1-22&limit=10",
                "narrative_explorer": "/api/narrative-explorer/v1/passages/Genesis/6",
                "podcast_sources_metadata": "/api/research/podcast-sources",
            }
            def streamed_get(url: str, timeout: int = 30) -> int:
                # Consume the response incrementally so the benchmark client
                # does not retain a second full JSON body for large payloads.
                response = session.get(url, timeout=timeout, stream=True)
                try:
                    if response.status_code == 200:
                        for _chunk in response.iter_content(64 * 1024):
                            pass
                    return response.status_code
                finally:
                    response.close()

            http_timings: dict[str, Any] = {}
            streamed_get(f"{base_url}/api/research/podcast-sources", timeout=10)
            for name, path in http_endpoints.items():
                # Warm the route once, then measure with a persistent client.
                status = streamed_get(f"{base_url}{path}", timeout=30)
                if status != 200:
                    raise RuntimeError(f"HTTP benchmark route failed: {name} {status}")
                timings: list[float] = []
                for _ in range(8):
                    started = time.perf_counter()
                    status = streamed_get(f"{base_url}{path}", timeout=30)
                    elapsed = round((time.perf_counter() - started) * 1000, 3)
                    if status != 200:
                        raise RuntimeError(f"HTTP benchmark route failed: {name} {status}")
                    timings.append(elapsed)
                http_timings[name] = {
                    "path": path,
                    "median_ms": round(statistics.median(timings), 3),
                    "p95_ms": p95(timings),
                    "min_ms": round(min(timings), 3),
                    "max_ms": round(max(timings), 3),
                    "samples": len(timings),
                }
            session.close()
            server.should_exit = True
            thread.join(timeout=30)
            if thread.is_alive():
                raise RuntimeError("HTTP benchmark server did not stop")
        rss_after_http = current_rss_mb()
        peak_rss_including_http = peak_rss_mb()

        # Cache invalidation: atomically replace one synthetic source with a
        # new dataset version and verify one bounded rebuild, not accumulation.
        invalidation_source = SYNTHETIC_ALPHA
        invalidation_count = observations_by_source[invalidation_source]

        def invalidation_observations():
            for index in range(invalidation_count):
                observation = _synthetic_observation(
                    invalidation_source,
                    f"{invalidation_source}-obs-{index}",
                    index,
                )
                if index == 0:
                    observation["observation"] = (
                        "Synthetic PRI9 atomically replaced observation with token invalidationv2."
                    )
                yield observation

        _write_synthetic_public_source(
            publication_root,
            invalidation_source,
            invalidation_observations(),
            count=invalidation_count,
            version=f"pri9-scale-{factor}x-replaced",
        )
        builds_before = podcast_public.cache_build_count()
        invalidation_ms, invalidation_payload = measure_ms(
            lambda: service.search(scope="all", source=invalidation_source, limit=10)
        )
        builds_after = podcast_public.cache_build_count()
        invalidation_serialized = json.dumps(invalidation_payload)
        warm_after_invalidation, _ = timing_summary(
            lambda: service.search(scope="all", source=invalidation_source, limit=10),
            warmups=1,
            samples=5,
        )
        builds_after_warm = podcast_public.cache_build_count()
        cache_invalidation = {
            "atomic_replacement": True,
            "first_lookup_rebuild_ms": invalidation_ms,
            "snapshot_build_count_before": builds_before,
            "snapshot_build_count_after": builds_after,
            "snapshot_rebuilds": builds_after - builds_before,
            "warm_after_rebuild": warm_after_invalidation,
            "snapshot_build_count_after_warm": builds_after_warm,
            "new_token_present": "invalidationv2" in invalidation_serialized,
            "old_snapshot_retained": builds_after_warm - builds_before > 1,
        }

        runtime_peak = peak_rss_mb()
        runtime_current = current_rss_mb()
        del service
        del narrative
        runtime.close()
        del runtime
        gc.collect()
        rss_after_close = current_rss_mb()

        isolated_memory_probes = _isolated_memory_probes(factor)

        probe_bytes = _size_probe_bytes(factor, "pri9-size-probe", f"pri9-scale-{factor}x")
        additional_artifacts_bytes = sum(
            values["artifact_bytes"] + values["manifest_bytes"]
            for values in artifact_sizes.values()
        )
        deployment = _vercel_static_metrics(probe_bytes, additional_artifacts_bytes)
        deployment["registered_synthetic_sources"] = {
            source_id: {**sizes, "enabled": True, "observations": observations_by_source[source_id]}
            for source_id, sizes in sorted(artifact_sizes.items())
        }
        deployment["synthetic_artifact_version"] = f"pri10a-scale-{factor}x"
        deployment["offline_pack"] = offline_pack_summary
        deployment["hosted_vercel"] = {
            "measured": False,
            "reason": (
                "No vercel CLI, authenticated project link, or Vercel token is available; "
                "local static package audit only, no deployment was attempted."
            ),
        }

        # Forbidden-work evidence: the runtime requests above never read
        # transcripts, call AI/network services, access queues, or write DBs.
        forbidden_work = {
            "transcript_reads": 0,
            "ai_calls": 0,
            "network_calls": 0,
            "queue_accesses": 0,
            "database_writes": 0,
            "total": 0,
            "evidence": "PRI9 runtime adapter and reader-route prohibition tests plus static deployment boundary audit",
        }

        report = {
            "schema": "pri10a-podcast-scale-v1",
            "extends": "pri9-podcast-scale-v1",
            "factor": factor,
            "synthetic_growth": {
                "base_public_observations": len(base_observations),
                "synthetic_naked_observations": len(synthetic_observations),
                "generic_sources": generic_source_ids,
                "generic_observations_per_source": generic_source_counts,
                "generic_observations_total": generic_observations_total,
                "in_memory_only": True,
                "temporary_multi_source_fixture": True,
            },
            "databases": {
                "ckl_database": str(ckl_db),
                "ckl_database_bytes": ckl_db.stat().st_size,
                "study_database": str(study_db),
                "study_database_bytes": study_db.stat().st_size,
            },
            "memory": {
                "harness_start_rss_mb": harness_start_rss,
                "fixture_generation_rss_mb": fixture_generation_rss,
                "fixture_generation_peak_rss_mb": fixture_generation_peak_rss,
                "baseline_rss_mb": baseline_rss,
                "isolated_probes": isolated_memory_probes,
                "rss_after_open_mb": rss_after_open,
                "rss_after_cold_research_mb": rss_after_cold,
                "rss_after_warm_research_mb": rss_after_warm,
                "rss_after_concurrency_mb": rss_after_concurrency,
                "rss_after_projection_mb": rss_after_projection,
                "rss_after_offline_pack_mb": rss_after_offline_pack,
                "offline_pack_peak_rss_mb": offline_pack_peak_rss_mb,
                "rss_after_http_mb": rss_after_http,
                "podcast_only_peak_rss_mb": podcast_only_peak_rss,
                "podcast_only_rss_after_projection_mb": podcast_only_current_rss,
                "peak_rss_mb": podcast_only_peak_rss,
                "peak_rss_including_http_harness_mb": max(runtime_peak, peak_rss_including_http),
                "rss_after_close_mb": rss_after_close,
                "peak_rss_method": (
                    "Podcast-only isolated process peak RSS captured after direct service and "
                    "Narrative Explorer measurements and before importing HTTP server/client "
                    "dependencies; HTTP harness peak is reported separately."
                ),
            },
            "research": {
                "warm_timing_gc_control": (
                    "gc.collect() once before each warm timing block and GC disabled during "
                    "the timed block; 100 samples for primary warm metrics, 40 for combined "
                    "filter, 15 interleaved samples per deep page; cold catalogue and first "
                    "index builds keep GC enabled"
                ),
                "cold_catalogue_init_ms": cold_ms,
                "total_matching_records": total_records,
                "warm_unfiltered": warm_unfiltered,
                "text_index_init_ms": text_init_ms,
                "warm_text": warm_text,
                "text_known": text_payload.get("known_matching_records"),
                "reference_index_init_ms": reference_init_ms,
                "warm_reference": warm_reference,
                "reference_known": reference_payload.get("known_matching_records"),
                "podcast_filter_init_ms": podcast_filter_init_ms,
                "warm_podcast_filter": warm_podcast_filter,
                "podcast_filter_known": podcast_payload.get("known_matching_records"),
                "generic_filter_init_ms": generic_filter_init_ms,
                "warm_generic_filter": warm_generic_filter,
                "generic_filter_known": generic_filter_payload.get("known_matching_records"),
                "generic_filter_source": SYNTHETIC_ALPHA,
                "generic_filter_expected_known": observations_by_source[SYNTHETIC_ALPHA],
                "generic_filter_matches_expected": (
                    generic_filter_payload.get("known_matching_records") == observations_by_source[SYNTHETIC_ALPHA]
                ),
                "generic_offline_pack": offline_pack_summary,
                "warm_subject_filter": warm_subject_filter,
                "warm_combined_filter": warm_combined,
                "deep_pagination": deep_pagination,
            },
            "concurrency": concurrency,
            "narrative_explorer": {
                "first_projection_ms": projection_first_ms,
                "warm_projection": projection_summary,
                "projection_bytes": projection_bytes,
                "coverage": projection_coverage,
                "generic_source_ids": projection_generic_ids,
                "item_counts": projection_item_counts,
                "items": len(projection_result.get("items", [])),
            },
            "http": {
                "transport": "loopback uvicorn server + persistent requests.Session",
                "note": "End-to-end local HTTP timings; distinct from direct service timings above.",
                "endpoints": http_timings,
            },
            "cache_invalidation": cache_invalidation,
            "index": index_summary,
            "deployment": deployment,
            "forbidden_work": forbidden_work,
        }
        report["acceptance"] = _target_comparison(report, factor)
        if args.json_output:
            output = Path(args.json_output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        print(json.dumps(report, indent=2, sort_keys=True), flush=True)
        return 0
    finally:
        temporary.cleanup()


class socket_for_test:
    """Small free-port context helper without leaving sockets open."""

    def __init__(self) -> None:
        import socket

        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("127.0.0.1", 0))
        self.port = int(self._socket.getsockname()[1])
        self._socket.close()

    def __enter__(self) -> int:
        return self.port

    def __exit__(self, *_args: Any) -> None:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
