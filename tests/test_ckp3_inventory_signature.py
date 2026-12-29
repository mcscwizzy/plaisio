"""CKP3 cache and invalidation coverage for CKL source inventory identity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from framework.canonical_library.retrieval import indexer
from framework.canonical_library.retrieval.indexer import (
    inventory_signature,
    inventory_tree_signature,
)


def _legacy_inventory_signature(root: Path) -> str:
    payload = []
    for relative in indexer._inventory_relative_paths(root):
        path = root / relative
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        payload.append(
            (relative, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, "json")
        )
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "ckl"
    (root / "objects" / "books").mkdir(parents=True)
    (root / "manifest.json").write_text('{"schema_version":"1"}', encoding="utf-8")
    (root / "objects" / "books" / "john.json").write_text(
        '{"id":"john","title":"John"}', encoding="utf-8"
    )
    return root


def test_inventory_signature_matches_exact_legacy_payload_and_tracks_content(
    tmp_path: Path,
) -> None:
    root = _root(tmp_path)
    first = inventory_signature(root)
    assert first == _legacy_inventory_signature(root)
    assert inventory_signature(root) == first

    path = root / "objects" / "books" / "john.json"
    content = path.read_text(encoding="utf-8")
    path.write_text(content.replace("John", "Jude"), encoding="utf-8")
    changed = inventory_signature(root)
    assert changed != first
    assert changed == _legacy_inventory_signature(root)
    assert len(path.read_bytes()) == len(content.encode("utf-8"))


def test_inventory_listing_cache_detects_added_removed_files_and_directories(
    tmp_path: Path,
) -> None:
    root = _root(tmp_path)
    initial = inventory_signature(root)

    added = root / "objects" / "books" / "genesis.json"
    added.write_text('{"id":"genesis","title":"Genesis"}', encoding="utf-8")
    with_added = inventory_signature(root)
    assert with_added != initial
    assert with_added == _legacy_inventory_signature(root)

    added.unlink()
    assert inventory_signature(root) == initial

    new_dir = root / "objects" / "places"
    new_dir.mkdir()
    (new_dir / "jerusalem.json").write_text('{"id":"jerusalem"}', encoding="utf-8")
    with_directory = inventory_signature(root)
    assert with_directory != initial
    assert with_directory == _legacy_inventory_signature(root)

    manifest = root / "manifest.json"
    manifest.write_text('{"schema_version":"2"}', encoding="utf-8")
    changed_manifest = inventory_signature(root)
    assert changed_manifest != with_directory
    assert changed_manifest == _legacy_inventory_signature(root)


def test_inventory_tree_signature_tracks_structure_and_manifest_without_content_reads(
    tmp_path: Path,
) -> None:
    root = _root(tmp_path)
    first = inventory_tree_signature(root)
    assert inventory_tree_signature(root) == first

    (root / "objects" / "books" / "extra.json").write_text("{}", encoding="utf-8")
    added = inventory_tree_signature(root)
    assert added != first

    (root / "objects" / "books" / "extra.json").unlink()
    removed = inventory_tree_signature(root)
    assert removed != added

    (root / "manifest.json").write_text('{"schema_version":"2"}', encoding="utf-8")
    assert inventory_tree_signature(root) != first


def test_inventory_listing_cache_is_bounded(tmp_path: Path) -> None:
    roots = []
    for index in range(indexer._INVENTORY_LISTING_CACHE_MAX + 4):
        root = tmp_path / f"root-{index}"
        (root / "objects" / "books").mkdir(parents=True)
        (root / "manifest.json").write_text("{}", encoding="utf-8")
        (root / "objects" / "books" / "item.json").write_text(
            '{"id":"item"}', encoding="utf-8"
        )
        roots.append(root)
        inventory_signature(root)
    assert (
        len(indexer._INVENTORY_LISTING_CACHE)
        <= indexer._INVENTORY_LISTING_CACHE_MAX
    )
