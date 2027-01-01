"""Safe bounded fetch transport and retry/error classification for PRI3.

All requests go through ``SafeFetcher``. The fetcher validates HTTPS official
hosts, rejects unsafe URLs and private network destinations, follows redirects
manually while validating every destination, enforces a response size limit,
and classifies errors. Authentication and usage-limit responses are never
retried and are reported as a paused condition by the stage engine.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any, Callable, Mapping
import urllib.error
import urllib.request
from urllib.parse import urlparse

from .security import (
    FetchError,
    SecurityError,
    TransportResponse,
    resolve_public_addresses,
    resolve_redirect,
    resolve_relative_file,
    validate_url,
)

DEFAULT_MAX_BYTES = 5_000_000
DEFAULT_MAX_REDIRECTS = 5
DEFAULT_MAX_RETRIES = 2
DEFAULT_TIMEOUT_SECONDS = 10.0

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
TRANSIENT_STATUSES = {408, 425, 500, 502, 503, 504}
AUTH_STATUSES = {401, 403}
USAGE_LIMIT_STATUSES = {429}


class TransportError(Exception):
    """Transport-level network failure prior to an HTTP response."""


@dataclass(frozen=True)
class FetchResult:
    requested_url: str
    final_url: str
    status: int
    headers: dict[str, str]
    body: bytes
    content_type: str
    retrieval_time: str
    redirects: tuple[str, ...]
    attempts: int

    @property
    def byte_size(self) -> int:
        return len(self.body)


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if str(key).lower() == lowered:
            return str(value)
    return None


def _retrieval_time(clock: Callable[[], Any] | None) -> str:
    value = clock() if clock is not None else datetime.now(timezone.utc)
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalize_content_type(headers: Mapping[str, str]) -> str:
    value = _header(headers, "Content-Type") or ""
    return value.split(";", 1)[0].strip().lower()


def _is_usage_limit_response(status: int, headers: Mapping[str, str], body: bytes) -> bool:
    if status in USAGE_LIMIT_STATUSES:
        return True
    remaining = _header(headers, "X-RateLimit-Remaining")
    if remaining is not None and remaining.strip() == "0":
        return True
    retry_after = _header(headers, "Retry-After")
    if retry_after is not None and status in {503, 429}:
        return True
    if len(body) <= 4096 and body.strip().startswith(b"{"):
        try:
            payload = json.loads(body.decode("utf-8", errors="replace"))
        except (ValueError, UnicodeDecodeError):
            return False
        if isinstance(payload, Mapping):
            code = str(payload.get("code") or payload.get("error") or "").lower()
            if "usage_limit" in code or "quota" in code or "rate_limit" in code or "usage limit" in code:
                return True
    return False


class SafeFetcher:
    def __init__(
        self,
        *,
        transport: Callable[[str, float, int], TransportResponse] | None = None,
        resolver: Callable[[str], list[str]] | None = None,
        clock: Callable[[], Any] | None = None,
        sleep: Callable[[float], None] | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        backoff_base: float = 0.25,
    ) -> None:
        self.transport = transport or UrllibTransport(max_bytes=max_bytes, timeout=timeout)
        self.resolver = resolver if resolver is not None else None
        self.clock = clock
        self.sleep = sleep if sleep is not None else time.sleep
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects
        self.max_retries = max_retries
        self.timeout = timeout
        self.backoff_base = backoff_base
        self.call_count = 0

    def _ensure_public_host(self, url: str, allowed_hosts: tuple[str, ...]) -> None:
        try:
            validated = validate_url(url, allowed_hosts)
            parsed = urlparse(validated)
            hostname = parsed.hostname or ""
            resolve_public_addresses(hostname, resolver=self.resolver)
        except SecurityError as exc:
            raise FetchError(
                exc.code,
                "unsafe",
                exc.message,
                retryable=False,
                details={"url": url, **exc.details},
            ) from exc
        except OSError as exc:
            raise FetchError(
                "FETCH_TRANSIENT_ERROR",
                "transient",
                "DNS resolution failed for the requested host.",
                retryable=True,
                details={"url": url, "error": type(exc).__name__},
            ) from exc

    def _fetch_once(
        self,
        requested_url: str,
        allowed_hosts: tuple[str, ...],
        allowed_content_types: set[str] | None,
    ) -> tuple[FetchResult, int]:
        current_url = requested_url
        redirects: list[str] = []
        for redirect_index in range(self.max_redirects + 1):
            self._ensure_public_host(current_url, allowed_hosts)
            self.call_count += 1
            try:
                response = self.transport(current_url, self.timeout, self.max_bytes)
            except FetchError:
                raise
            except TransportError as exc:
                raise FetchError(
                    "FETCH_TRANSIENT_ERROR",
                    "transient",
                    "Network transport failed.",
                    retryable=True,
                    details={"url": current_url, "error": str(exc)},
                ) from exc
            except (OSError, TimeoutError) as exc:
                raise FetchError(
                    "FETCH_TRANSIENT_ERROR",
                    "transient",
                    "Network transport failed.",
                    retryable=True,
                    details={"url": current_url, "error": type(exc).__name__},
                ) from exc
            if not isinstance(response, TransportResponse):
                raise FetchError(
                    "FETCH_INVALID_TRANSPORT_RESPONSE",
                    "permanent",
                    "Transport returned an invalid response object.",
                )
            headers = {str(key): str(value) for key, value in response.headers.items()}
            status = int(response.status)
            body = response.body
            if not isinstance(body, (bytes, bytearray)):
                body = str(body).encode("utf-8")
            body = bytes(body)
            if status in REDIRECT_STATUSES:
                if redirect_index >= self.max_redirects:
                    raise FetchError(
                        "FETCH_REDIRECT_BLOCKED",
                        "unsafe",
                        "Redirect count exceeds the configured maximum.",
                        details={"url": current_url},
                    )
                location = _header(headers, "Location")
                try:
                    destination = resolve_redirect(current_url, location or "")
                    validate_url(destination, allowed_hosts)
                    parsed_destination = urlparse(destination)
                    resolve_public_addresses(
                        parsed_destination.hostname or "",
                        resolver=self.resolver,
                    )
                except (SecurityError, OSError) as exc:
                    code = exc.code if isinstance(exc, SecurityError) else "FETCH_TRANSIENT_ERROR"
                    raise FetchError(
                        code,
                        "unsafe",
                        "Redirect destination was rejected.",
                        details={"url": current_url, "location": location},
                    ) from exc
                redirects.append(destination)
                current_url = destination
                continue
            if status in AUTH_STATUSES:
                raise FetchError(
                    "FETCH_AUTH_ERROR",
                    "auth",
                    "Authentication or authorization failed.",
                    status=status,
                    retryable=False,
                    details={"url": current_url},
                )
            if _is_usage_limit_response(status, headers, body):
                raise FetchError(
                    "FETCH_USAGE_LIMIT",
                    "usage_limit",
                    "Provider usage limit or rate limit reached.",
                    status=status,
                    retryable=False,
                    details={"url": current_url, "retry_after": _header(headers, "Retry-After")},
                )
            if status in TRANSIENT_STATUSES:
                raise FetchError(
                    "FETCH_TRANSIENT_ERROR",
                    "transient",
                    "Transient HTTP failure.",
                    status=status,
                    retryable=True,
                    details={"url": current_url},
                )
            if status < 200 or status >= 300:
                raise FetchError(
                    "FETCH_HTTP_ERROR",
                    "permanent",
                    "Permanent HTTP failure.",
                    status=status,
                    retryable=False,
                    details={"url": current_url},
                )
            if len(body) > self.max_bytes:
                raise FetchError(
                    "FETCH_RESPONSE_TOO_LARGE",
                    "oversized",
                    "Response exceeds the configured byte limit.",
                    status=status,
                    details={"url": current_url, "byte_size": len(body), "max_bytes": self.max_bytes},
                )
            content_type = _normalize_content_type(headers)
            if allowed_content_types is not None:
                if not content_type or content_type not in allowed_content_types:
                    raise FetchError(
                        "FETCH_UNSUPPORTED_CONTENT",
                        "unsupported",
                        "Response content type is not supported for this stage.",
                        status=status,
                        details={"url": current_url, "content_type": content_type},
                    )
            result = FetchResult(
                requested_url=requested_url,
                final_url=current_url,
                status=status,
                headers=headers,
                body=body,
                content_type=content_type,
                retrieval_time=_retrieval_time(self.clock),
                redirects=tuple(redirects),
                attempts=0,
            )
            return result, redirect_index
        raise FetchError(
            "FETCH_REDIRECT_BLOCKED",
            "unsafe",
            "Redirect handling failed closed.",
            details={"url": requested_url},
        )

    def fetch(
        self,
        url: str,
        *,
        allowed_hosts: list[str] | tuple[str, ...],
        allowed_content_types: list[str] | set[str] | tuple[str, ...] | None = None,
    ) -> FetchResult:
        hosts = tuple(str(host) for host in allowed_hosts)
        allowed_types = (
            {str(item).lower() for item in allowed_content_types}
            if allowed_content_types is not None
            else None
        )
        attempts_allowed = max(0, int(self.max_retries)) + 1
        last_error: FetchError | None = None
        for attempt in range(attempts_allowed):
            try:
                result, redirect_count = self._fetch_once(url, hosts, allowed_types)
                return FetchResult(
                    requested_url=result.requested_url,
                    final_url=result.final_url,
                    status=result.status,
                    headers=result.headers,
                    body=result.body,
                    content_type=result.content_type,
                    retrieval_time=result.retrieval_time,
                    redirects=result.redirects,
                    attempts=attempt + 1,
                )
            except FetchError as exc:
                last_error = exc
                if not exc.retryable or attempt >= attempts_allowed - 1:
                    raise
                self.sleep(self.backoff_base * (2 ** attempt))
        assert last_error is not None
        raise last_error


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class UrllibTransport:
    """Default HTTPS transport with manual redirect handling."""

    def __init__(self, *, max_bytes: int = DEFAULT_MAX_BYTES, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.max_bytes = max_bytes
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirectHandler())

    def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
        request = urllib.request.Request(
            url,
            method="GET",
            headers={"User-Agent": "PLAISIO-podcast-research/1.0", "Accept-Encoding": "identity"},
        )
        limit = min(max_bytes, self.max_bytes) + 1
        try:
            with self._opener.open(request, timeout=timeout) as response:
                body = response.read(limit)
                return TransportResponse(
                    status=int(response.status),
                    headers={str(key): str(value) for key, value in response.headers.items()},
                    body=body,
                )
        except urllib.error.HTTPError as exc:
            body = exc.read(limit) if exc.fp is not None else b""
            return TransportResponse(
                status=int(exc.code),
                headers={str(key): str(value) for key, value in (exc.headers or {}).items()},
                body=body,
            )
        except urllib.error.URLError as exc:
            raise TransportError(str(exc.reason)) from exc


class FixtureTransport:
    """Test-only mocked transport driven by a synthetic JSON fixture file."""

    def __init__(self, responses: Mapping[str, Any], *, base_dir: Path) -> None:
        self.responses = dict(responses)
        self.base_dir = Path(base_dir).resolve()
        self.calls: list[str] = []
        self._indices: dict[str, int] = {}

    @classmethod
    def from_file(cls, path: Path) -> "FixtureTransport":
        fixture_path = Path(path).resolve()
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        if not isinstance(payload, Mapping) or not isinstance(payload.get("responses"), Mapping):
            raise ValueError("Transport fixture must contain a responses object.")
        return cls(payload["responses"], base_dir=fixture_path.parent)

    def __call__(self, url: str, timeout: float, max_bytes: int) -> TransportResponse:
        self.calls.append(url)
        spec = self.responses.get(url)
        if isinstance(spec, list):
            index = self._indices.get(url, 0)
            if not spec:
                spec = {"status": 404, "headers": {"Content-Type": "text/plain"}, "body": "not found"}
            else:
                spec = spec[min(index, len(spec) - 1)]
                self._indices[url] = index + 1
        if spec is None:
            return TransportResponse(
                status=404,
                headers={"Content-Type": "text/plain"},
                body=b"fixture response not found",
            )
        if not isinstance(spec, Mapping):
            raise TransportError("Fixture response entry must be an object.")
        status = int(spec.get("status", 200))
        raw_headers = spec.get("headers") or {}
        headers = {str(key): str(value) for key, value in raw_headers.items()}
        if "body_file" in spec:
            body_path = resolve_relative_file(self.base_dir, str(spec["body_file"]), error_code="FIXTURE_PATH_UNSAFE")
            body = body_path.read_bytes()
        else:
            body_value = spec.get("body", "")
            body = body_value.encode("utf-8") if isinstance(body_value, str) else bytes(body_value)
        return TransportResponse(status=status, headers=headers, body=body)


__all__ = [
    "AUTH_STATUSES",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_REDIRECTS",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SECONDS",
    "FetchResult",
    "FixtureTransport",
    "SafeFetcher",
    "TRANSIENT_STATUSES",
    "TransportError",
    "TransportResponse",
    "UrllibTransport",
    "USAGE_LIMIT_STATUSES",
]
