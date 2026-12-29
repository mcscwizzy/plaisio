"""CKP3 strict provider invalidation and immutable-deployment reuse coverage."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from bhf_web.services import ckl_provider as provider_module
from bhf_web.services.ckl_provider import VerifiedCKLProvider
from framework.canonical_library.database_builder import build_database
from framework.canonical_library.repository import CKLRepositoryConfig
from framework.canonical_library.sqlite_repository import SQLiteCanonicalLibrary
from tests.canonical_library.helpers import make_object, write_library


def _config(root: Path, database: Path):
    return CKLRepositoryConfig(
        backend="sqlite",
        database_path=str(database),
        json_root=str(root),
        stale_database_policy="error",
        read_only=True,
    )


def _source(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "ckl-source"
    write_library(root, [make_object("john", "book", "John", ["Gospel of John"])])
    database = tmp_path / "ckl.sqlite"
    build_database(root, database)
    return root, database


def test_mutable_local_detects_same_size_in_place_json_content_change(tmp_path: Path) -> None:
    root, database = _source(tmp_path)
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    library = provider.get_library()
    assert isinstance(library, SQLiteCanonicalLibrary)
    assert provider.get_library() is library

    object_path = root / "objects" / "books" / "john.json"
    payload = json.loads(object_path.read_text(encoding="utf-8"))
    payload["title"] = "Jude"
    object_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RuntimeError, match="canonical repository is stale"):
        provider.get_library()
    provider.close()


def test_mutable_local_detects_replaced_corrupt_database_and_stale_manifest(
    tmp_path: Path,
) -> None:
    root, database = _source(tmp_path)
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    assert isinstance(provider.get_library(), SQLiteCanonicalLibrary)

    database.write_bytes(b"replaced corrupt database bytes")
    with pytest.raises(RuntimeError, match="canonical repository is corrupt"):
        provider.get_library()
    provider.close()

    root, database = _source(tmp_path / "manifest-case")
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    assert isinstance(provider.get_library(), SQLiteCanonicalLibrary)
    manifest = root / "manifest.json"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["generated_at"] = "changed"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(RuntimeError, match="canonical repository is stale"):
        provider.get_library()
    provider.close()


def test_mutable_local_detects_schema_and_payload_changes(tmp_path: Path) -> None:
    root, database = _source(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE ckl_metadata SET value = '999' WHERE key = 'database_schema_version'"
        )
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    with pytest.raises(RuntimeError):
        provider.get_library()
    assert provider.snapshot()["successful_initializations"] == 0
    provider.close()


def test_vercel_immutable_reuse_is_single_flight_and_skips_reinventory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, database = _source(tmp_path)
    calls = {"loader": 0, "inventory": 0}
    original_inventory = provider_module.inventory_signature

    def counting_inventory(value):
        calls["inventory"] += 1
        return original_inventory(value)

    monkeypatch.setattr(provider_module, "inventory_signature", counting_inventory)
    monkeypatch.setenv("VERCEL", "1")

    class Library:
        closed = False

        def close(self):
            self.closed = True

    library = Library()
    entered = threading.Event()
    release = threading.Event()
    lock = threading.Lock()

    def loader(_config):
        with lock:
            calls["loader"] += 1
        entered.set()
        assert release.wait(timeout=5)
        return library

    provider = VerifiedCKLProvider(
        config_provider=lambda: _config(root, database),
        library_loader=loader,
    )
    barrier = threading.Barrier(5)

    def request():
        barrier.wait(timeout=5)
        return provider.get_library()

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(request) for _ in range(4)]
        barrier.wait(timeout=5)
        assert entered.wait(timeout=5)
        release.set()
        results = [future.result(timeout=5) for future in futures]
    assert all(result is library for result in results)
    assert calls["loader"] == 1
    initial_inventory_calls = calls["inventory"]
    assert initial_inventory_calls >= 2

    for _ in range(20):
        assert provider.get_library() is library
    assert calls["inventory"] == initial_inventory_calls
    assert provider.snapshot()["successful_initializations"] == 1

    provider.close()
    assert library.closed is True
    assert provider._immutable_verified == {}


def test_vercel_immutable_guard_detects_added_file_manifest_and_database_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VERCEL", "1")

    root, database = _source(tmp_path / "added")
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    assert isinstance(provider.get_library(), SQLiteCanonicalLibrary)
    (root / "objects" / "books" / "extra.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Vercel CKL index is stale"):
        provider.get_library()
    provider.close()

    root, database = _source(tmp_path / "manifest")
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    assert isinstance(provider.get_library(), SQLiteCanonicalLibrary)
    (root / "manifest.json").write_text('{"changed":true}', encoding="utf-8")
    with pytest.raises(RuntimeError):
        provider.get_library()
    provider.close()

    root, database = _source(tmp_path / "database")
    provider = VerifiedCKLProvider(config_provider=lambda: _config(root, database))
    assert isinstance(provider.get_library(), SQLiteCanonicalLibrary)
    database.write_bytes(b"corrupt")
    with pytest.raises(RuntimeError, match="Vercel CKL SQLite index failed verification"):
        provider.get_library()
    provider.close()


def test_provider_immutable_cache_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERCEL", "1")
    provider = VerifiedCKLProvider(
        config_provider=lambda: _config(tmp_path / "unused", tmp_path / "unused.sqlite"),
        library_loader=lambda _config: object(),
    )
    for index in range(22):
        root = tmp_path / f"root-{index}"
        write_library(root, [make_object("john", "book", "John", ["Gospel of John"])])
        database = tmp_path / f"index-{index}.sqlite"
        config = _config(root, database)
        provider._config_provider = lambda config=config: config
        provider.get_library()
    assert len(provider._immutable_verified) <= 16
    provider.close()
