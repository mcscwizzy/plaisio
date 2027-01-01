"""Audit the local Vercel package composition and documented capacity ceilings.

Usage:
  python tools/ckp5/vercel_package.py [--ckl-db PATH] [--tyndale-db PATH] \
      [--json-output PATH]

The calculation follows tracked files, `.vercelignore`, and the generated CKL
and Tyndale artifacts from the production image. It is a local static audit, not
a Vercel CLI staging output or a hosted function bundle measurement.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
STANDARD_BUNDLE_BYTES = 500 * 1024 * 1024
TMP_BUDGET_BYTES = 500 * 1024 * 1024
LEGACY_OBSERVED_LIMIT_BYTES = 225 * 1024 * 1024


def _patterns() -> list[str]:
    path = ROOT / ".vercelignore"
    if not path.is_file():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _matches_ignore(path: str, entry: str) -> bool:
    normalized = path.strip("/")
    pattern = entry.rstrip("/")
    if pattern.startswith("/"):
        pattern = pattern[1:]
    if entry.endswith("/"):
        return normalized == pattern or normalized.startswith(pattern + "/")
    if pattern.endswith("/**"):
        prefix = pattern[:-3].rstrip("/")
        return normalized == prefix or normalized.startswith(prefix + "/")
    if pattern.startswith("**/"):
        suffix = pattern[3:]
        return fnmatch.fnmatchcase(normalized, suffix) or fnmatch.fnmatchcase(
            "/" + normalized, "*/" + suffix
        )
    if "**/" in pattern:
        return fnmatch.fnmatchcase(normalized, pattern) or fnmatch.fnmatchcase(
            "/" + normalized, "*/" + pattern.replace("**/", "")
        )
    if pattern.endswith("*"):
        return fnmatch.fnmatchcase(normalized, pattern) or normalized.startswith(pattern[:-1])
    if any(char in pattern for char in "*?["):
        regex = re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
        return re.fullmatch(regex, normalized) is not None
    return normalized == pattern or normalized.startswith(pattern + "/")


def is_excluded(path: str) -> bool:
    excluded = False
    for entry in _patterns():
        if entry.startswith("!"):
            candidate = entry[1:]
            if _matches_ignore(path, candidate):
                excluded = False
            continue
        if _matches_ignore(path, entry):
            excluded = True
    return excluded


def tracked_included_files() -> list[str]:
    output = subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT
    ).decode("utf-8").split("\0")
    return [path for path in output if path and not is_excluded(path)]


def include_files_value() -> str:
    project = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    return str(project["functions"]["bhf_web/app.py"]["includeFiles"])


def _split_top_level(value: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in value:
        if char == "{":
            depth += 1
            current.append(char)
        elif char == "}":
            depth -= 1
            current.append(char)
        elif char == "," and depth == 0:
            if current:
                parts.append("".join(current))
                current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current))
    return parts


def _expand_braces(pattern: str) -> list[str]:
    match = re.search(r"\{([^{}]+)\}", pattern)
    if match is None:
        return [pattern]
    results: list[str] = []
    for option in match.group(1).split(","):
        results.extend(_expand_braces(pattern[:match.start()] + option + pattern[match.end():]))
    return results


def include_patterns() -> list[str]:
    raw = include_files_value()
    items = _split_top_level(raw[1:-1]) if raw.startswith("{") and raw.endswith("}") else [raw]
    expanded: list[str] = []
    for item in items:
        expanded.extend(_expand_braces(item))
    return [item for item in expanded if item]


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    output = ["^"]
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if index + 1 < len(pattern) and pattern[index + 1] == "*":
                index += 2
                if index < len(pattern) and pattern[index] == "/":
                    index += 1
                    output.append("(?:.*/)?")
                else:
                    output.append(".*")
                continue
            output.append("[^/]*")
        elif char == "?":
            output.append("[^/]")
        else:
            output.append(re.escape(char))
        index += 1
    output.append("$")
    return re.compile("".join(output))


def matches_vercel_include(path: str) -> bool:
    normalized = path.strip("/")
    return any(_glob_to_regex(pattern).match(normalized) for pattern in include_patterns())


TOP_LEVEL_PUBLIC_DATA_FILES = {
    "bhf_web/data/naked_bible_public.json",
    "bhf_web/data/naked_bible_public_beta.json",
    "bhf_web/data/naked_bible_community_beta.json",
    "bhf_web/data/podcast_public_sources.json",
}
PUBLICATION_PATH_RE = re.compile(
    r"^bhf_web/data/podcast-publication/([a-z0-9][a-z0-9_-]*)/([a-z0-9][a-z0-9_-]*)\.(public|manifest)\.json$"
)


def classify_vercel_data_path(path: str, enabled_source_ids: set[str]) -> tuple[str, str | None]:
    """Classify a bhf_web/data path against the safe Vercel inclusion contract.

    Returns ``(kind, reason)`` where kind is ``safe_top_level``,
    ``safe_publication``, or ``violation``.
    """

    normalized = path.strip("/")
    if normalized in TOP_LEVEL_PUBLIC_DATA_FILES:
        return "safe_top_level", None
    match = PUBLICATION_PATH_RE.match(normalized)
    if match:
        source_id, filename_source, _kind = match.groups()
        if filename_source != source_id:
            return "violation", "publication artifact filename does not match its source directory"
        if source_id not in enabled_source_ids:
            return "violation", "publication artifact source is not enabled in the public registry"
        return "safe_publication", None
    if normalized.startswith("bhf_web/data/podcast-publication/"):
        return "violation", "publication path is not an allowed .public.json or .manifest.json artifact"
    if normalized.startswith("bhf_web/data/"):
        return "violation", "data path is not an allowed top-level public JSON file"
    return "not_data", None


def audit_vercel_include_boundary(
    tracked_files: list[str] | None = None,
    *,
    enabled_source_ids: set[str] | None = None,
) -> dict[str, Any]:
    if tracked_files is None:
        output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8").split("\0")
        tracked_files = [path for path in output if path]
    if enabled_source_ids is None:
        enabled_source_ids = set()
        registry_path = ROOT / "bhf_web/data/podcast_public_sources.json"
        if registry_path.is_file():
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            for source in registry.get("sources") or []:
                if isinstance(source, dict) and source.get("enabled") is True and source.get("source_id"):
                    enabled_source_ids.add(str(source["source_id"]))
    included_data_files: list[str] = []
    violations: list[dict[str, str]] = []
    excluded_unsafe_data_files: list[str] = []
    for path in sorted(tracked_files):
        if not path.startswith("bhf_web/data/"):
            continue
        included = matches_vercel_include(path)
        if not included:
            if path not in TOP_LEVEL_PUBLIC_DATA_FILES and path.startswith("bhf_web/data/"):
                excluded_unsafe_data_files.append(path)
            continue
        included_data_files.append(path)
        kind, reason = classify_vercel_data_path(path, enabled_source_ids)
        if kind == "violation":
            violations.append({"path": path, "reason": reason or "unsafe data path"})
    raw = include_files_value()
    return {
        "include_files_value": raw,
        "include_files_length": len(raw),
        "include_files_within_256_chars": len(raw) <= 256,
        "patterns": include_patterns(),
        "broad_data_glob_present": "bhf_web/data/**" in include_patterns(),
        "publication_patterns_explicit": (
            "bhf_web/data/podcast-publication/*/*.public.json" in include_patterns()
            and "bhf_web/data/podcast-publication/*/*.manifest.json" in include_patterns()
        ),
        "enabled_registry_source_ids": sorted(enabled_source_ids),
        "matched_tracked_data_files": included_data_files,
        "excluded_unsafe_data_files": excluded_unsafe_data_files,
        "violations": violations,
        "safe_for_private_or_unpublished_research": bool(
            len(raw) <= 256
            and "bhf_web/data/**" not in include_patterns()
            and not violations
        ),
        "method": (
            "Local static glob audit of vercel.json includeFiles against tracked files and the "
            "public registry; not a hosted Vercel bundle inspection."
        ),
    }


def category(path: str) -> str:
    if path == "framework/lexical/database/lexicon.sqlite.gz":
        return "lexicon compressed seed"
    if path == "bhf_web/static/data/lexicon/lexicon-pack.json.gz":
        return "offline lexicon pack"
    if path.startswith("framework/canonical_library/objects/"):
        return "CKL JSON objects"
    if path.startswith("framework/canonical_library/"):
        return "CKL schema, curations, and metadata"
    if path.startswith("bhf_agent/data/"):
        return "bundled Bible/agent data"
    if path.startswith("bhf_web/static/"):
        return "web static assets"
    if path == "bhf_web/data/podcast_public_sources.json" or path.startswith("bhf_web/data/podcast-publication/"):
        return "public podcast registry and artifacts"
    if path.startswith("bhf_web/data/"):
        return "Naked Bible public data"
    if path.startswith("bhf_web/"):
        return "web application code and templates"
    if path.startswith("bhf_agent/"):
        return "agent code"
    if path.startswith("framework/"):
        return "framework code"
    return "other repository files"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ckl-db", default=str(ROOT / ".bhf-data" / "ckp5-ckl.sqlite"))
    parser.add_argument(
        "--tyndale-db",
        default=str(ROOT / ".bhf-benchmark-evidence" / "ckp5-results" / "docker-tyndale.sqlite"),
    )
    parser.add_argument("--json-output")
    args = parser.parse_args()

    files = tracked_included_files()
    categories: dict[str, dict[str, int]] = {}
    source_bytes = 0
    missing_files = 0
    for relative in files:
        path = ROOT / relative
        if not path.is_file():
            missing_files += 1
            continue
        size = path.stat().st_size
        source_bytes += size
        bucket = categories.setdefault(category(relative), {"files": 0, "bytes": 0})
        bucket["files"] += 1
        bucket["bytes"] += size

    ckl_path = Path(args.ckl_db)
    tyndale_path = Path(args.tyndale_db)
    ckl_bytes = ckl_path.stat().st_size if ckl_path.is_file() else None
    tyndale_bytes = tyndale_path.stat().st_size if tyndale_path.is_file() else None
    generated = (ckl_bytes or 0) + (tyndale_bytes or 0)
    staged_bytes = source_bytes + generated

    expanded_lexicon_bytes = 384_135_168
    offline_pack_bytes = 8_832_836
    tmp_used = expanded_lexicon_bytes + offline_pack_bytes

    def growth(limit: int) -> dict[str, Any]:
        headroom = max(0, limit - staged_bytes)
        extra_ckl_factor = headroom / ckl_bytes if ckl_bytes else None
        total_ckl_factor = 1 + extra_ckl_factor if extra_ckl_factor is not None else None
        return {
            "limit_bytes": limit,
            "limit_mib": round(limit / (1024 * 1024), 2),
            "headroom_bytes": headroom,
            "headroom_mib": round(headroom / (1024 * 1024), 2),
            "extra_ckl_factor": round(extra_ckl_factor, 2) if extra_ckl_factor is not None else None,
            "total_ckl_factor": round(total_ckl_factor, 2) if total_ckl_factor is not None else None,
            "object_ceiling": round(687 * total_ckl_factor) if total_ckl_factor else None,
        }

    registry_path = ROOT / "bhf_web/data/podcast_public_sources.json"
    publication_root = ROOT / "bhf_web/data/podcast-publication"
    publication_files: list[dict[str, Any]] = []
    if publication_root.is_dir():
        for artifact_path in sorted(publication_root.rglob("*")):
            if not artifact_path.is_file():
                continue
            relative = artifact_path.relative_to(ROOT).as_posix()
            size = artifact_path.stat().st_size
            publication_files.append({
                "path": relative,
                "bytes": size,
                "mib": round(size / (1024 * 1024), 3),
                "within_current_10_mib_budget": size <= 10 * 1024 * 1024,
                "excluded_by_vercelignore": is_excluded(relative),
            })
    report = {
        "method": "local static audit: tracked files minus .vercelignore plus generated Vercel CKL/Tyndale artifacts",
        "included_source": {
            "files": len(files),
            "bytes": source_bytes,
            "mib": round(source_bytes / (1024 * 1024), 2),
            "missing_files": missing_files,
            "categories": dict(sorted(categories.items(), key=lambda item: item[1]["bytes"], reverse=True)),
        },
        "generated_artifacts": {
            "ckl_path": str(ckl_path),
            "ckl_bytes": ckl_bytes,
            "ckl_mib": round(ckl_bytes / (1024 * 1024), 2) if ckl_bytes else None,
            "tyndale_path": str(tyndale_path),
            "tyndale_bytes": tyndale_bytes,
            "tyndale_mib": round(tyndale_bytes / (1024 * 1024), 2) if tyndale_bytes else None,
        },
        "staged_total": {
            "bytes": staged_bytes,
            "mib": round(staged_bytes / (1024 * 1024), 2),
            "mb_decimal": round(staged_bytes / 1_000_000, 2),
            "excludes": "Python runtime, installed Python dependencies, bytecode, and Vercel build output",
        },
        "podcast_public": {
            "registry_path": "bhf_web/data/podcast_public_sources.json",
            "registry_bytes": registry_path.stat().st_size if registry_path.is_file() else None,
            "publication_files": publication_files,
            "publication_total_bytes": sum(item["bytes"] for item in publication_files),
            "single_source_artifact_budgets_bytes": {
                "1x": 10 * 1024 * 1024,
                "5x": 25 * 1024 * 1024,
                "10x": 50 * 1024 * 1024,
            },
            "synthetic_growth_artifacts_are_temporary": True,
        },
        "vercel_include_boundary": audit_vercel_include_boundary(),
        "documented_limits": {
            "standard_python_bundle_bytes": STANDARD_BUNDLE_BYTES,
            "tmp_budget_bytes": TMP_BUDGET_BYTES,
            "historically_observed_preview_limit_bytes": LEGACY_OBSERVED_LIMIT_BYTES,
            "historical_limit_note": "Prior NE-7/NE-7R2 previews failed at an observed 225 MB cap; the current PR preview deployment completed Ready, so the effective hosted limit or Large Functions path must be confirmed from hosted build logs.",
        },
        "runtime_tmp_storage": {
            "expanded_lexicon_bytes": expanded_lexicon_bytes,
            "offline_pack_bytes": offline_pack_bytes,
            "conservative_used_bytes": tmp_used,
            "headroom_bytes": max(0, TMP_BUDGET_BYTES - tmp_used),
            "headroom_mib": round(max(0, TMP_BUDGET_BYTES - tmp_used) / (1024 * 1024), 2),
            "percent_of_budget": round(tmp_used / TMP_BUDGET_BYTES * 100, 2),
        },
        "growth_ceiling": {
            "at_500_mib_limit": growth(STANDARD_BUNDLE_BYTES),
            "at_80_percent_of_500_mib": growth(int(STANDARD_BUNDLE_BYTES * 0.8)),
            "assumptions": "Source files and Tyndale database stay at current size; generated CKL SQLite grows proportionally with canonical object count; runtime/dependency overhead excluded.",
        },
        "hosted_cli": {
            "vercel_cli_installed": False,
            "authenticated_preview_measured": False,
            "reason": "No vercel CLI, .vercel project link, or Vercel token is available in the workspace; no deployment protection or credentials were changed.",
        },
    }
    if args.json_output:
        output = Path(args.json_output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
