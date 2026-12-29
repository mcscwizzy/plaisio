"""Measure filesystem identity and bridge resolver calls in isolation."""

import collections
import functools
import time

from fastapi.testclient import TestClient

from bhf_web.app import app
from bhf_web.services import ckl_provider
from bhf_web.services.narrative_explorer import NarrativeExplorerService


def main():
    spans = collections.defaultdict(list)

    def track(owner, name):
        original = getattr(owner, name)

        @functools.wraps(original)
        def timed(*args, **kwargs):
            start = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                spans[name].append((time.perf_counter() - start) * 1000)

        setattr(owner, name, timed)

    for name in (
        "inventory_signature",
        "manifest_fingerprint",
        "inventory_content_signature",
    ):
        track(ckl_provider, name)
    track(NarrativeExplorerService, "_lookup_bridge_source")
    track(ckl_provider.VerifiedCKLProvider, "get_library")
    with TestClient(app) as c:
        for book, chapter in [("Genesis", 6), ("Deuteronomy", 32), ("John", 1)] * 2:
            spans.clear()
            r = c.get(f"/api/narrative-explorer/v1/passages/{book}/{chapter}")
            r.raise_for_status()
            print(
                book, chapter, {k: (len(v), round(sum(v), 2)) for k, v in spans.items()}
            )


if __name__ == "__main__":
    main()
