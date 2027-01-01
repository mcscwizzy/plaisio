"""Streamed JSON responses for large deterministic public payloads."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from fastapi.responses import StreamingResponse

_STREAM_JSON_CHUNK_SIZE = 256 * 1024


def stream_json_response(
    payload: Any,
    *,
    status_code: int = 200,
    headers: Mapping[str, str] | None = None,
) -> StreamingResponse:
    """Serialize *payload* incrementally without one full JSON string/bytes copy."""

    def generate() -> Any:
        encoder = json.JSONEncoder(
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
        buffer: list[str] = []
        size = 0
        for chunk in encoder.iterencode(payload):
            buffer.append(chunk)
            size += len(chunk)
            if size >= _STREAM_JSON_CHUNK_SIZE:
                yield "".join(buffer).encode("utf-8")
                buffer.clear()
                size = 0
        if buffer:
            yield "".join(buffer).encode("utf-8")

    return StreamingResponse(
        generate(),
        status_code=status_code,
        headers=dict(headers) if headers else None,
        media_type="application/json",
    )
