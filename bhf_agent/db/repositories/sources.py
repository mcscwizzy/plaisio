"""Repositories for source registry reads and source-reference lookups."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..common import DEFAULT_DB_PATH, StudyDataError
from ..connection import connect


EnsureSchema = Callable[[Any], None]

_SOURCE_REFERENCE_TABLES = (
    ("biblical_places", "place"),
    ("map_routes", "route"),
    ("historical_layers", "historical_layer"),
    ("political_context_layers", "political_context_layer"),
    ("archaeology_sites", "archaeology_site"),
    ("archaeology_items", "archaeology_item"),
    ("manuscript_items", "manuscript_item"),
)


def list_sources(
    path: str | Path = DEFAULT_DB_PATH,
    *,
    ensure_schema: EnsureSchema,
) -> list[dict[str, Any]]:
    with connect(path) as connection:
        ensure_schema(connection)
        rows = connection.execute("SELECT * FROM sources ORDER BY label").fetchall()
    return [source_from_row(row) for row in rows]


def get_source(
    source_id: str,
    path: str | Path = DEFAULT_DB_PATH,
    *,
    ensure_schema: EnsureSchema,
) -> dict[str, Any]:
    with connect(path) as connection:
        ensure_schema(connection)
        row = connection.execute(
            "SELECT * FROM sources WHERE id = ?",
            (source_id,),
        ).fetchone()
        if row is None:
            raise StudyDataError("source not found")
        source = source_from_row(row)
        references = _source_references_from_connection(connection, source_id)
    source["reference_count"] = len(references)
    source["references"] = references
    return source


def get_sources_batch(
    source_ids: list[str] | tuple[str, ...] | set[str],
    path: str | Path = DEFAULT_DB_PATH,
    *,
    ensure_schema: EnsureSchema,
) -> dict[str, dict[str, Any]]:
    """Load many source records and their references with fixed query count."""

    ids = sorted({str(source_id).strip() for source_id in source_ids if str(source_id).strip()})
    if not ids:
        return {}
    sources: dict[str, dict[str, Any]] = {}
    references: dict[str, list[dict[str, Any]]] = {}
    union_selects = "\n                UNION ALL\n                ".join(
        f"SELECT {position} AS table_order, '{item_type}' AS item_type, "
        f"source_id, id, name FROM {table} "
        f"WHERE source_id IN (__PLACEHOLDERS__)"
        for position, (table, item_type) in enumerate(_SOURCE_REFERENCE_TABLES)
    )
    # Seven tables share one UNION query, so bound parameters stay well below
    # SQLite's limit with chunks of 100 source ids.
    with connect(path) as connection:
        ensure_schema(connection)
        for start in range(0, len(ids), 100):
            chunk = ids[start:start + 100]
            placeholders = ",".join("?" for _ in chunk)
            rows = connection.execute(
                f"SELECT * FROM sources WHERE id IN ({placeholders})",
                chunk,
            ).fetchall()
            for row in rows:
                source_id = str(row["id"])
                sources[source_id] = source_from_row(row)
                references.setdefault(source_id, [])
            if not rows:
                continue
            reference_sql = union_selects.replace("__PLACEHOLDERS__", placeholders)
            reference_rows = connection.execute(
                reference_sql
                + "\n                ORDER BY table_order, source_id, name",
                chunk * len(_SOURCE_REFERENCE_TABLES),
            ).fetchall()
            for row in reference_rows:
                source_id = str(row["source_id"])
                if source_id not in references:
                    continue
                references[source_id].append(
                    {
                        "item_type": str(row["item_type"]),
                        "id": row["id"],
                        "name": row["name"],
                    }
                )
    for source_id, source in sources.items():
        source_references = references.get(source_id, [])
        source["reference_count"] = len(source_references)
        source["references"] = source_references
    return sources


def _source_references_from_connection(connection: Any, source_id: str) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    for table, item_type in _SOURCE_REFERENCE_TABLES:
        rows = connection.execute(
            f"SELECT id, name FROM {table} WHERE source_id = ? ORDER BY name",
            (source_id,),
        ).fetchall()
        for row in rows:
            references.append(
                {
                    "item_type": item_type,
                    "id": row["id"],
                    "name": row["name"],
                }
            )
    return references


def source_from_row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "label": row["label"],
        "url": row["url"],
        "source_type": row["source_type"] if "source_type" in row.keys() else "",
        "license": row["license"],
        "notes": row["notes"],
    }


def source_reference_count(
    source_id: str,
    path: str | Path = DEFAULT_DB_PATH,
    *,
    ensure_schema: EnsureSchema,
) -> int:
    total = 0
    with connect(path) as connection:
        ensure_schema(connection)
        for table, _item_type in _SOURCE_REFERENCE_TABLES:
            row = connection.execute(
                f"SELECT COUNT(*) AS count FROM {table} WHERE source_id = ?",
                (source_id,),
            ).fetchone()
            total += int(row["count"]) if row else 0
    return total


def source_references(
    source_id: str,
    path: str | Path = DEFAULT_DB_PATH,
    *,
    ensure_schema: EnsureSchema,
) -> list[dict[str, Any]]:
    references: list[dict[str, Any]] = []
    with connect(path) as connection:
        ensure_schema(connection)
        for table, item_type in _SOURCE_REFERENCE_TABLES:
            rows = connection.execute(
                f"SELECT id, name FROM {table} WHERE source_id = ? ORDER BY name",
                (source_id,),
            ).fetchall()
            for row in rows:
                references.append(
                    {
                        "item_type": item_type,
                        "id": row["id"],
                        "name": row["name"],
                    }
                )
    return references
