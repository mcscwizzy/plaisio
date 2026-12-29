"""Profile fresh-process and warm ASGI requests with existing CKL diagnostic spans."""

import collections
import concurrent.futures
import json
import resource
import time

from fastapi.testclient import TestClient

from bhf_web import cold_start_diagnostics as diagnostics


def main():
    stages = collections.defaultdict(list)

    def record(event, **fields):
        if event == "stage_complete":
            stages[fields["stage"]].append(fields["elapsed_ms"])

    diagnostics._emit = record
    t = time.perf_counter()
    from bhf_web.app import app

    print("import_ms", (time.perf_counter() - t) * 1000, flush=True)
    with TestClient(app) as client:
        ne = "/api/narrative-explorer/v1/passages/Genesis/6"
        lib = "/api/research/library?scope=all&limit=10"

        def get(path):
            t = time.perf_counter()
            response = client.get(path)
            ms = (time.perf_counter() - t) * 1000
            print(
                "route",
                path[:90],
                response.status_code,
                round(ms, 2),
                len(response.content),
                flush=True,
            )
            response.raise_for_status()
            return response.json()

        for i in range(5):
            stages.clear()
            get(ne)
            print(
                "stages",
                json.dumps({k: round(sum(v), 2) for k, v in stages.items()}),
                flush=True,
            )
        for i in range(4):
            page = get(lib)
            get(lib + "&cursor=" + page["pagination"]["next_cursor"])
            get(lib + "&q=covenant")
            get(lib + "&subject=biblical_geography")
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            list(pool.map(get, [ne] * 4))
        print("rss", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    main()
