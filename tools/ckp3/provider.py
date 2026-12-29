"""Measure CKP3 local mutable and immutable-deployment provider acquisition."""

from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path

from bhf_web.services.ckl_provider import VerifiedCKLProvider
from framework.canonical_library import CKLRepositoryConfig
from framework.canonical_library.retrieval.indexer import (
    inventory_signature,
    inventory_tree_signature,
)


def _samples(fn, count: int = 100) -> dict[str, float]:
    fn()
    values = []
    for _ in range(count):
        started = time.perf_counter()
        fn()
        values.append((time.perf_counter() - started) * 1000)
    ordered = sorted(values)
    return {
        "median_ms": round(statistics.median(values), 4),
        "p95_ms": round(ordered[(95 * count + 99) // 100 - 1], 4),
        "max_ms": round(max(values), 4),
    }


def main() -> None:
    root = Path(os.environ.get("BHF_CKL_ROOT") or "framework/canonical_library").resolve()
    database = Path(os.environ["BHF_CKL_DATABASE_PATH"]).resolve()
    config = CKLRepositoryConfig(
        backend="sqlite",
        database_path=str(database),
        json_root=str(root),
        stale_database_policy="error",
        read_only=True,
    )
    print(
        json.dumps(
            {
                "measure": "inventory_signature_local_strict",
                **_samples(lambda: inventory_signature(root), count=30),
            }
        ),
        flush=True,
    )
    print(
        json.dumps(
            {
                "measure": "inventory_tree_signature_immutable_guard",
                **_samples(lambda: inventory_tree_signature(root), count=100),
            }
        ),
        flush=True,
    )

    local_provider = VerifiedCKLProvider(config_provider=lambda: config)
    local_provider.get_library()
    print(
        json.dumps(
            {
                "measure": "provider_warm_local_mutable",
                **_samples(local_provider.get_library, count=100),
            }
        ),
        flush=True,
    )
    print(json.dumps({"local_metrics": local_provider.snapshot()}), flush=True)
    local_provider.close()

    previous = os.environ.get("VERCEL")
    os.environ["VERCEL"] = "1"
    try:
        immutable_provider = VerifiedCKLProvider(config_provider=lambda: config)
        immutable_provider.get_library()
        print(
            json.dumps(
                {
                    "measure": "provider_warm_immutable_deployment",
                    **_samples(immutable_provider.get_library, count=100),
                }
            ),
            flush=True,
        )
        print(
            json.dumps({"immutable_metrics": immutable_provider.snapshot()}),
            flush=True,
        )
        immutable_provider.close()
    finally:
        if previous is None:
            os.environ.pop("VERCEL", None)
        else:
            os.environ["VERCEL"] = previous


if __name__ == "__main__":
    main()
