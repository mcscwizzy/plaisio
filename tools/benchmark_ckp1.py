"""Measure uncapped Scripture retrieval against a disposable CKL build."""

import json
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from framework.canonical_library.database_builder import build_database
from framework.canonical_library.sqlite_repository import SQLiteCanonicalRepository

PASSAGES = (
    "Genesis 1", "Genesis 6", "Exodus 3", "Deuteronomy 32", "Psalm 82",
    "Isaiah 6", "John 1", "John 10", "Acts 2", "Revelation 12",
    "Genesis 1:1", "John 10:30-38",
)


def main():
    with tempfile.TemporaryDirectory(prefix="plaisio-ckp1-") as directory:
        database = Path(directory) / "ckl.sqlite"
        start = time.perf_counter()
        build_database(ROOT / "framework/canonical_library", database)
        print(json.dumps(dict(build_seconds=time.perf_counter() - start, bytes=database.stat().st_size)))
        repo = SQLiteCanonicalRepository(database)
        try:
            for passage in PASSAGES:
                def lookup():
                    return repo.retrieve_by_scripture_reference(passage, limit=sys.maxsize)

                count = len(lookup())
                samples = []
                for _ in range(30):
                    start = time.perf_counter()
                    lookup()
                    samples.append((time.perf_counter() - start) * 1000)
                print(json.dumps(dict(passage=passage, matches=count, median_ms=statistics.median(samples),
                                      p95_ms=sorted(samples)[math.ceil(.95 * len(samples)) - 1], max_ms=max(samples))))
        finally:
            repo.close()


if __name__ == "__main__":
    main()
