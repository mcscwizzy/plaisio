"""Measure concurrent request latency, throughput, and server RSS under uvicorn."""

import concurrent.futures
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[2]


def stats(values):
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, (95 * len(ordered) + 99) // 100 - 1))
    return {
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(ordered[index], 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
    }


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def server_rss_mb(pid):
    output = subprocess.check_output(
        ["ps", "-o", "rss=", "-p", str(pid)], text=True
    ).strip()
    return round(int(output) / 1024, 2) if output else None


class RssSampler:
    def __init__(self, pid, interval=0.05):
        self.pid = pid
        self.interval = interval
        self.samples = []
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self.stop_event.is_set():
            try:
                value = server_rss_mb(self.pid)
                if value is not None:
                    self.samples.append(value)
            except Exception:
                pass
            self.stop_event.wait(self.interval)

    def start(self):
        self.samples.clear()
        self.stop_event.clear()
        self.thread.start()
        return self

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=2)
        return {
            "min_mb": min(self.samples) if self.samples else None,
            "max_mb": max(self.samples) if self.samples else None,
            "samples": len(self.samples),
        }


def concurrent_batch(base_url, path, concurrency, count, timeout=120):
    def request_once(client):
        start = time.perf_counter()
        response = client.get(base_url + path)
        elapsed = (time.perf_counter() - start) * 1000
        return response.status_code, elapsed, len(response.content)

    started = time.perf_counter()
    results = []
    local = threading.local()
    clients = []
    clients_lock = threading.Lock()

    def task(_):
        client = getattr(local, "client", None)
        if client is None:
            client = httpx.Client(timeout=timeout)
            local.client = client
            with clients_lock:
                clients.append(client)
        return request_once(client)

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(task, None) for _ in range(count)]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
    for client in clients:
        client.close()
    wall = time.perf_counter() - started
    latencies = [item[1] for item in results]
    errors = sum(1 for item in results if item[0] != 200)
    return {
        "concurrency": concurrency,
        "requests": count,
        "wall_s": round(wall, 3),
        "throughput_rps": round(count / wall, 2),
        "errors": errors,
        "response_bytes": results[0][2] if results else None,
        **stats(latencies),
    }


def wait_ready(client, base_url, timeout=30):
    deadline = time.perf_counter() + timeout
    last_error = None
    while time.perf_counter() < deadline:
        try:
            response = client.get(
                base_url + "/api/research/library?scope=general_research&limit=1"
            )
            if response.status_code == 200:
                return
            last_error = response.status_code
        except Exception as exc:  # noqa: BLE001 - keep polling until timeout
            last_error = type(exc).__name__
        time.sleep(0.05)
    raise RuntimeError(f"server did not become ready: {last_error}")


def main():
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    environment = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
    }
    environment.setdefault("BHF_DATA_DIR", str(ROOT / ".bhf-data/ckp1-data"))
    environment.setdefault(
        "BHF_CKL_DATABASE_PATH", str(ROOT / ".bhf-data/ckp1-ckl.sqlite")
    )
    environment.setdefault("BHF_CKL_BACKEND", "sqlite")
    environment.setdefault("BHF_CKL_STALE_DATABASE_POLICY", "error")
    log_path = ROOT / ".bhf-benchmark-evidence/ckp1-results/uvicorn.log"
    log_handle = open(log_path, "w", encoding="utf-8")
    started = time.perf_counter()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "bhf_web.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=environment,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    try:
        with httpx.Client(timeout=120) as client:
            wait_ready(client, base_url)
            startup_s = time.perf_counter() - started
            print(
                json.dumps(
                    {
                        "server_startup_seconds": round(startup_s, 3),
                        "pid": process.pid,
                        "rss_after_startup_mb": server_rss_mb(process.pid),
                    }
                ),
                flush=True,
            )

            ne_path = "/api/narrative-explorer/v1/passages/Genesis/6"
            research_path = "/api/research/library?scope=all&limit=10"

            # Cold first Narrative Explorer request after server startup.
            start = time.perf_counter()
            response = client.get(base_url + ne_path)
            response.raise_for_status()
            print(
                json.dumps(
                    {
                        "phase": "cold_first_narrative_explorer",
                        "ms": round((time.perf_counter() - start) * 1000, 3),
                        "bytes": len(response.content),
                        "rss_mb": server_rss_mb(process.pid),
                    }
                ),
                flush=True,
            )

            # Warm both route services.
            for _ in range(3):
                client.get(base_url + ne_path).raise_for_status()
            for _ in range(2):
                client.get(base_url + research_path).raise_for_status()
            warm_samples = []
            for _ in range(5):
                start = time.perf_counter()
                client.get(base_url + ne_path).raise_for_status()
                warm_samples.append(round((time.perf_counter() - start) * 1000, 3))
            print(
                json.dumps(
                    {
                        "phase": "warm_single",
                        "narrative_explorer_ms": round(
                            statistics.median(warm_samples), 3
                        ),
                        "samples_ms": warm_samples,
                        "rss_mb": server_rss_mb(process.pid),
                    }
                ),
                flush=True,
            )

            for route_label, path in (
                ("narrative_explorer", ne_path),
                ("research_library", research_path),
            ):
                for concurrency in (1, 2, 4, 8):
                    count = 16
                    sampler = RssSampler(process.pid).start()
                    before = server_rss_mb(process.pid)
                    result = concurrent_batch(base_url, path, concurrency, count)
                    memory = sampler.stop()
                    after = server_rss_mb(process.pid)
                    print(
                        json.dumps(
                            {
                                "route": route_label,
                                "rss_before_mb": before,
                                "rss_after_mb": after,
                                "rss_during": memory,
                                **result,
                            }
                        ),
                        flush=True,
                    )
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        log_handle.close()


if __name__ == "__main__":
    main()
