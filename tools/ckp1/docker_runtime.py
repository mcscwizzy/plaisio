"""Measure an existing BHf web container's startup, requests, and memory."""

import json
import os
import re
import socket
import statistics
import subprocess
import sys
import time

import httpx


ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stats(values):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[index], 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
        "samples_ms": [round(value, 3) for value in values],
    }


def container_memory(name):
    output = subprocess.check_output(
        ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name],
        text=True,
    ).strip()
    match = re.search(r"([\d.]+)\s*([KMG]i?B)", output)
    if not match:
        return output
    value = float(match.group(1))
    unit = match.group(2).replace("i", "")
    scale = {"B": 1 / 1048576, "KB": 1 / 1024, "MB": 1, "GB": 1024}[unit]
    return round(value * scale, 2)


def main():
    worktree = "--worktree" in sys.argv
    positional = [value for value in sys.argv[1:] if value != "--worktree"]
    image = positional[0] if positional else os.environ.get("CKP1_DOCKER_IMAGE")
    if not image:
        raise SystemExit("pass a Docker image ID or tag")
    name = f"ckp1-docker-{os.getpid()}"
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    command = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "-p",
        f"127.0.0.1:{port}:8080",
    ]
    if worktree:
        command += [
            "--entrypoint",
            "python",
            "-w",
            "/app/current",
            "-v",
            f"{ROOT}:/app/current:ro",
            "-e",
            "PYTHONPATH=/app/current",
            "-e",
            "BHF_DATA_DIR=/tmp/bhf-data",
            "-e",
            "BHF_STUDY_DB_PATH=/app/current/.bhf-data/ckp1-data/study.sqlite",
            "-e",
            "BHF_STUDY_DB_READ_ONLY=1",
            "-e",
            "BHF_CKL_BACKEND=sqlite",
            "-e",
            "BHF_CKL_DATABASE_PATH=/app/current/.bhf-data/ckp1-ckl.sqlite",
            "-e",
            "BHF_CKL_ROOT=/app/current/framework/canonical_library",
            "-e",
            "BHF_CKL_STALE_DATABASE_POLICY=error",
        ]
    command.append(image)
    if worktree:
        command += [
            "-m",
            "uvicorn",
            "bhf_web.app:app",
            "--host",
            "0.0.0.0",
            "--port",
            "8080",
            "--log-level",
            "warning",
        ]
    started = time.perf_counter()
    subprocess.run(command, check=True, capture_output=True, text=True)
    try:
        with httpx.Client(timeout=120) as client:
            deadline = time.perf_counter() + 180
            ready = False
            while time.perf_counter() < deadline:
                try:
                    response = client.get(base_url + "/api/health")
                    if response.status_code == 200:
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.05)
            if not ready:
                raise RuntimeError("container did not become healthy")
            startup = time.perf_counter() - started
            print(
                json.dumps(
                    {
                        "image": image,
                        "worktree_mounted": worktree,
                        "startup_to_health_seconds": round(startup, 3),
                        "rss_mb": container_memory(name),
                    }
                ),
                flush=True,
            )

            ne_path = "/api/narrative-explorer/v1/passages/Genesis/6"
            research_path = "/api/research/library?scope=all&limit=10"
            start = time.perf_counter()
            response = client.get(base_url + ne_path)
            response.raise_for_status()
            print(
                json.dumps(
                    {
                        "phase": "cold_first_narrative_explorer",
                        "ms": round((time.perf_counter() - start) * 1000, 3),
                        "bytes": len(response.content),
                        "rss_mb": container_memory(name),
                    }
                ),
                flush=True,
            )
            for label, path, samples in (
                ("narrative_explorer", ne_path, 20),
                ("research_library", research_path, 20),
            ):
                first_start = time.perf_counter()
                response = client.get(base_url + path)
                response.raise_for_status()
                first_ms = round((time.perf_counter() - first_start) * 1000, 3)
                timings = []
                for _ in range(samples):
                    start = time.perf_counter()
                    response = client.get(base_url + path)
                    response.raise_for_status()
                    timings.append((time.perf_counter() - start) * 1000)
                print(
                    json.dumps(
                        {
                            "route": label,
                            "first_ms": first_ms,
                            "bytes": len(response.content),
                            "rss_mb": container_memory(name),
                            **stats(timings),
                        }
                    ),
                    flush=True,
                )
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


if __name__ == "__main__":
    main()
