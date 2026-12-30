"""Measure CKP5 production Docker runtime acceptance against a running container.

Usage:
  python tools/ckp5/docker_acceptance.py --base-url URL --container NAME \
      --image TAG [--json-output PATH]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import statistics
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    position = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return round(ordered[position], 3)


def get(base_url: str, path: str, timeout: float = 120.0) -> tuple[int, dict[str, str], bytes, float]:
    started = time.perf_counter()
    request = urllib.request.Request(base_url.rstrip("/") + path)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
                round((time.perf_counter() - started) * 1000, 3),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {key.lower(): value for key, value in exc.headers.items()},
            exc.read(),
            round((time.perf_counter() - started) * 1000, 3),
        )


def timing(base_url: str, path: str, *, warmups: int = 1, samples: int = 15) -> dict[str, Any]:
    for _ in range(warmups):
        status, _headers, _body, _ms = get(base_url, path)
        if status != 200:
            raise RuntimeError(f"{path} returned {status}")
    timings: list[float] = []
    body = b""
    headers: dict[str, str] = {}
    for _ in range(samples):
        status, headers, body, elapsed = get(base_url, path)
        if status != 200:
            raise RuntimeError(f"{path} returned {status}")
        timings.append(elapsed)
    return {
        "median_ms": round(statistics.median(timings), 3),
        "p95_ms": p95(timings),
        "min_ms": round(min(timings), 3),
        "max_ms": round(max(timings), 3),
        "samples": samples,
        "samples_ms": timings,
        "bytes": len(body),
        "content_type": headers.get("content-type"),
    }


def docker(*args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def docker_memory(container: str) -> dict[str, Any]:
    stats = docker(
        "stats",
        "--no-stream",
        "--format",
        "{{.MemUsage}}|{{.CPUPerc}}",
        container,
    )
    usage = stats.stdout.strip() if stats.returncode == 0 else ""
    match = re.search(r"([\d.]+)\s*([KMG]i?B)", usage)
    memory_mb = None
    if match:
        value = float(match.group(1))
        unit = match.group(2).replace("i", "")
        memory_mb = round(value * {"B": 1 / 1048576, "KB": 1 / 1024, "MB": 1, "GB": 1024}[unit], 2)
    execution = docker("exec", container, "sh", "-c", "grep -E 'VmRSS|VmHWM' /proc/1/status || true")
    return {
        "docker_stats": usage,
        "memory_mb": memory_mb,
        "proc_status": execution.stdout.strip(),
    }


def container_file_sha256(container: str, path: str) -> str:
    result = docker("exec", container, "sha256sum", path)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout.split()[0]


def cursor_at(cursor: str, offset: int) -> str:
    raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    data = json.loads(raw)
    data["offset"] = offset
    encoded = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(encoded).decode().rstrip("=")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--json-output")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    health = docker("inspect", "--format", "{{.State.Health.Status}}", args.container).stdout.strip()
    image_info = docker("image", "inspect", args.image)
    image_data = json.loads(image_info.stdout)[0] if image_info.returncode == 0 else {}
    database_verify = docker(
        "exec",
        args.container,
        "python",
        "-m",
        "framework.canonical_library",
        "verify-db",
        "--database",
        "/app/.bhf/ckl.sqlite",
    )
    container_db = docker("exec", args.container, "sh", "-c", "stat -c %s /app/.bhf/ckl.sqlite").stdout.strip()
    commentary_db = docker(
        "exec", args.container, "sh", "-c", "stat -c %s /app/.bhf-seed/commentary.sqlite 2>/dev/null || true"
    ).stdout.strip()
    local_db_path = ROOT / ".bhf-data" / "ckp5-ckl.sqlite"
    local_db_sha = None
    local_db_bytes = None
    if local_db_path.is_file():
        import hashlib

        digest = hashlib.sha256()
        with local_db_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        local_db_sha = digest.hexdigest()
        local_db_bytes = local_db_path.stat().st_size
    container_db_sha = container_file_sha256(args.container, "/app/.bhf/ckl.sqlite")

    rss_before = docker_memory(args.container)
    cold_started = time.perf_counter()
    ne_cold_path = "/api/narrative-explorer/v1/passages/Genesis/6"
    ne_status, _ne_headers, ne_body, ne_cold_ms = get(base_url, ne_cold_path)
    ne_cold_wall_ms = round((time.perf_counter() - cold_started) * 1000, 3)
    if ne_status != 200:
        raise RuntimeError(f"cold Narrative Explorer returned {ne_status}")
    rss_after_ne = docker_memory(args.container)
    ne_warm = timing(base_url, ne_cold_path, warmups=1, samples=15)

    research_path = "/api/research/library?scope=all&limit=20"
    research_status, _headers, research_body, research_cold_ms = get(base_url, research_path)
    if research_status != 200:
        raise RuntimeError(f"cold Research Library returned {research_status}")
    base_payload = json.loads(research_body)
    rss_after_cold_research = docker_memory(args.container)
    research_warm = timing(base_url, research_path, warmups=1, samples=15)
    text_path = "/api/research/library?scope=all&limit=10&" + urllib.parse.urlencode({"query": "covenant"})
    text_warm = timing(base_url, text_path, warmups=2, samples=15)
    reference_path = "/api/research/library?scope=all&limit=10&" + urllib.parse.urlencode(
        {"reference": "Genesis 6:1-22"}
    )
    reference_warm = timing(base_url, reference_path, warmups=2, samples=15)
    rss_after_warm = docker_memory(args.container)

    next_cursor = base_payload.get("pagination", {}).get("next_cursor")
    total_records = int(
        base_payload.get("total_matching_records")
        or base_payload.get("known_matching_records")
        or 0
    )
    pagination: dict[str, Any] = {}
    if next_cursor and total_records > 20:
        for label, offset in (("page_2", 20), ("offset_3000", min(3000, total_records - 20))):
            cursor = cursor_at(next_cursor, offset)
            path = "/api/research/library?scope=all&limit=20&cursor=" + urllib.parse.quote(cursor)
            summary = timing(base_url, path, warmups=1, samples=5)
            _status, _headers, body, _ms = get(base_url, path)
            payload = json.loads(body)
            pagination[label] = {
                **summary,
                "returned_records": payload.get("returned_records"),
                "offset": payload.get("pagination", {}).get("offset"),
            }

    offline: dict[str, Any] = {}
    for label, path in (
        ("offline_page", "/offline"),
        ("service_worker", "/sw.js"),
        ("offline_manifest", "/api/offline/manifest"),
    ):
        status, headers, body, elapsed = get(base_url, path)
        entry: dict[str, Any] = {
            "status": status,
            "bytes": len(body),
            "ms": elapsed,
            "cache_control": headers.get("cache-control"),
        }
        if label == "offline_manifest":
            payload = json.loads(body)
            entry["keys"] = sorted(payload.keys())
            packs = payload.get("packs") or []
            if isinstance(packs, dict):
                packs = list(packs.values())
            entry["packs"] = sorted(
                str(pack.get("id") or pack.get("pack_id") or name)
                for name, pack in (
                    (str(index), value) for index, value in enumerate(packs)
                )
                if isinstance(pack, dict)
            )[:20]
            entry["pack_count"] = len(packs)
        offline[label] = entry
    assets: dict[str, Any] = {}
    for path in (
        "/static/offline/db.js",
        "/static/data/lexicon/lexicon-pack.json.gz",
        "/manifest.webmanifest",
    ):
        status, headers, body, elapsed = get(base_url, path)
        assets[path] = {
            "status": status,
            "bytes": len(body),
            "ms": elapsed,
            "content_type": headers.get("content-type"),
        }
    rss_after_all = docker_memory(args.container)

    report = {
        "image": args.image,
        "base_url": base_url,
        "health": health,
        "image_info": {
            "id": image_data.get("Id"),
            "size_bytes": image_data.get("Size"),
            "created": image_data.get("Created"),
            "architecture": image_data.get("Architecture"),
        },
        "database": {
            "container_file_bytes": int(container_db) if container_db.isdigit() else container_db,
            "container_file_sha256": container_db_sha,
            "local_file_bytes": local_db_bytes,
            "local_file_sha256": local_db_sha,
            "reproducible_sha256_match": bool(local_db_sha and local_db_sha == container_db_sha),
            "verify_returncode": database_verify.returncode,
            "verify_stdout": database_verify.stdout.strip(),
            "verify_stderr": database_verify.stderr.strip(),
            "commentary_seed_bytes": int(commentary_db) if commentary_db.isdigit() else commentary_db,
        },
        "narrative_explorer": {
            "cold_ms": ne_cold_ms,
            "cold_wall_ms": ne_cold_wall_ms,
            "cold_bytes": len(ne_body),
            "warm": ne_warm,
        },
        "research_library": {
            "cold_catalogue_init_ms": research_cold_ms,
            "warm": research_warm,
            "total_matching_records": total_records,
            "text_warm": text_warm,
            "reference_warm": reference_warm,
            "pagination": pagination,
        },
        "offline": offline,
        "offline_assets": assets,
        "memory": {
            "before": rss_before,
            "after_cold_ne": rss_after_ne,
            "after_cold_research": rss_after_cold_research,
            "after_warm": rss_after_warm,
            "after_all": rss_after_all,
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
