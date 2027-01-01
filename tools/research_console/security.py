"""Local session, CSRF, origin, host, permission, and input safety checks.

State-changing requests require a signed local session, matching CSRF token,
and same-origin Origin/Referer header. DNS-rebinding Host headers, oversized
request bodies, unsafe paths/filenames, and credential-like fields are rejected.
Worker/admin/git actions and human review, rights, and publication actions use
separate permission sets.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

SESSION_COOKIE_NAME = "research_console_session"
SESSION_MAX_AGE_SECONDS = 12 * 60 * 60
MAX_REQUEST_BYTES = 1_000_000
MAX_TEXT_FIELD_CHARS = 4000
LOCAL_TEST_HOST_NAMES = ("testserver", "testclient")
ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "operator": ("view", "worker", "git"),
    "reviewer": ("view", "review", "rights", "publication"),
}
ROLE_LABELS = {
    "operator": "Operator (queue, registry, workers, prompts, backups)",
    "reviewer": "Human reviewer (editorial review, rights, publication)",
}
CREDENTIAL_FIELD_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "credential",
    "authorization",
    "access_token",
    "refresh_token",
    "private_key",
)
SENSITIVE_DETAIL_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "credential",
    "authorization",
    "cookie",
    "private_key",
    "transcript_text",
    "transcript_content",
    "normalized_text",
    "prompt_text",
)
CREDENTIAL_VALUE_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"https?://[^/\s:@]+:[^/\s@]+@"),
)
SAFE_FILENAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,160}$")
UNSAFE_PATH_CHARS = re.compile(r"[\x00-\x1f\x7f\\]")


class PayloadTooLargeError(Exception):
    """Raised by the request guard when a request body exceeds the limit."""


class ConsoleSecurityError(Exception):
    """Structured local console authentication or request security error."""

    def __init__(self, code: str, message: str, status_code: int = 403, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def sign_session(secret: str, payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = _b64encode(raw)
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(signature)}"


def verify_session(secret: str, token: str | None) -> dict[str, Any] | None:
    if not isinstance(token, str) or "." not in token:
        return None
    body, signature_part = token.split(".", 1)
    try:
        provided = _b64decode(signature_part)
    except (ValueError, TypeError):
        return None
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(provided, expected):
        return None
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except (ValueError, UnicodeError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    expires_at = payload.get("expires_at")
    if not isinstance(expires_at, (int, float)) or expires_at < time.time():
        return None
    role = payload.get("role")
    if role not in ROLE_PERMISSIONS:
        return None
    if not isinstance(payload.get("csrf"), str) or not payload["csrf"]:
        return None
    if tuple(payload.get("permissions") or ()) != ROLE_PERMISSIONS[role]:
        return None
    return payload


def build_session(secret: str, *, role: str, now: float | None = None) -> tuple[str, dict[str, Any]]:
    if role not in ROLE_PERMISSIONS:
        raise ConsoleSecurityError("SESSION_ROLE_INVALID", "Unknown console session role.", 400, role=role)
    issued_at = int(now if now is not None else time.time())
    payload = {
        "role": role,
        "permissions": list(ROLE_PERMISSIONS[role]),
        "csrf": secrets.token_urlsafe(24),
        "issued_at": issued_at,
        "expires_at": issued_at + SESSION_MAX_AGE_SECONDS,
    }
    return sign_session(secret, payload), payload


def identify_role(token: str, *, operator_token: str, reviewer_token: str) -> str | None:
    if not isinstance(token, str) or not token.strip():
        return None
    candidate = token.strip().encode("utf-8")
    if hmac.compare_digest(candidate, operator_token.encode("utf-8")):
        return "operator"
    if hmac.compare_digest(candidate, reviewer_token.encode("utf-8")):
        return "reviewer"
    return None


def request_origin_matches(request: Any) -> bool:
    host_header = str(request.headers.get("host") or request.url.netloc or "").strip().lower()
    if not host_header:
        return False
    expected_scheme = str(request.url.scheme or "http").lower()
    origin = str(request.headers.get("origin") or "").strip()
    candidate = origin or str(request.headers.get("referer") or "").strip()
    if not candidate:
        return False
    parsed = urlsplit(candidate)
    if parsed.scheme.lower() != expected_scheme:
        return False
    return parsed.netloc.lower() == host_header


def require_same_origin(request: Any) -> None:
    if not request_origin_matches(request):
        raise ConsoleSecurityError(
            "ORIGIN_INVALID",
            "State-changing requests require a same-origin Origin or Referer header.",
            403,
        )


def require_csrf(session: Mapping[str, Any], submitted: str | None) -> None:
    expected = str(session.get("csrf") or "")
    provided = str(submitted or "")
    if not expected or not provided or not hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8")):
        raise ConsoleSecurityError(
            "CSRF_TOKEN_INVALID",
            "The request is missing a valid CSRF token for this local session.",
            403,
        )


def session_has_permission(session: Mapping[str, Any] | None, permission: str) -> bool:
    if not isinstance(session, Mapping):
        return False
    return permission in tuple(session.get("permissions") or ())


def require_permission(session: Mapping[str, Any] | None, permission: str) -> None:
    if session is None:
        raise ConsoleSecurityError(
            "SESSION_REQUIRED",
            "Sign in with a local console token before changing state.",
            401,
        )
    if not session_has_permission(session, permission):
        raise ConsoleSecurityError(
            "PERMISSION_DENIED",
            "This local session does not have permission for this action group.",
            403,
            required_permission=permission,
            role=session.get("role"),
        )


def reject_credential_fields(fields: Mapping[str, Any]) -> None:
    for key in fields:
        lowered = str(key).lower()
        if lowered in {"_csrf", "csrf", "token"}:
            continue
        if lowered == "session_tokens" or any(fragment in lowered for fragment in CREDENTIAL_FIELD_FRAGMENTS):
            raise ConsoleSecurityError(
                "CONSOLE_CREDENTIAL_FIELD_FORBIDDEN",
                "The console does not accept or store credentials or API keys.",
                400,
                field=str(key),
            )


def _normalize_hostname(hostname: str) -> str:
    return str(hostname or "").strip().strip("[]").lower()


def allowed_host_names(config: Any) -> set[str]:
    """Return local Host header names accepted for this console instance."""

    names = {"127.0.0.1", "localhost", "::1", *LOCAL_TEST_HOST_NAMES}
    for attribute in ("host", "state_host"):
        value = getattr(config, attribute, None)
        if value:
            names.add(_normalize_hostname(str(value)))
    return {name for name in names if name}


def validate_host_header(
    host_header: Any,
    *,
    allowed_hosts: set[str] | frozenset[str] | tuple[str, ...],
    expected_port: int | None,
) -> tuple[bool, str]:
    """Validate the Host header to block DNS rebinding and foreign origins.

    The Host header must name an allowed loopback/local host and, when it
    includes a port, that port must match the console port.
    """

    raw = str(host_header or "").strip()
    if not raw or len(raw) > 255 or any(ch.isspace() or ch in "/\\@\x00" for ch in raw):
        return False, "host_missing_or_malformed"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        return False, "host_control_characters"
    candidate = raw if raw.startswith("[") or raw.count(":") <= 1 else f"[{raw}]"
    try:
        parsed = urlsplit(f"http://{candidate}")
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False, "host_parse_failed"
    if not hostname or parsed.username is not None or parsed.password is not None or parsed.path not in {"", "/"}:
        return False, "host_malformed"
    normalized = _normalize_hostname(hostname)
    allowed = {_normalize_hostname(item) for item in allowed_hosts}
    if normalized not in allowed:
        return False, "host_not_allowed"
    if port is not None and expected_port is not None and int(port) != int(expected_port):
        return False, "host_port_mismatch"
    return True, "ok"


def safe_relative_path(value: Any, *, field: str = "path") -> str:
    """Validate a normalized relative path with no traversal or control chars."""

    if not isinstance(value, str) or not value.strip():
        raise ConsoleSecurityError("PATH_INVALID", f"{field} must be a non-empty relative path.", 400, field=field)
    text = value.strip()
    if len(text) > 500 or text.startswith(("/", "~")) or UNSAFE_PATH_CHARS.search(text):
        raise ConsoleSecurityError("PATH_UNSAFE", f"{field} contains unsafe characters or is absolute.", 400, field=field)
    parts = text.split("/")
    if any(part in {"", ".", ".."} or part != part.strip() or len(part) > 200 for part in parts):
        raise ConsoleSecurityError("PATH_UNSAFE", f"{field} contains an unsafe path segment.", 400, field=field)
    return "/".join(parts)


def safe_filename(value: Any, *, field: str = "filename") -> str:
    """Validate a single untrusted filename."""

    if not isinstance(value, str) or not SAFE_FILENAME_PATTERN.match(value):
        raise ConsoleSecurityError(
            "FILENAME_UNSAFE",
            f"{field} must be a simple filename without path separators or control characters.",
            400,
            field=field,
        )
    return value


def resolve_within_root(
    base: Any,
    *parts: str,
    reject_symlink: bool = True,
    error_code: str = "PATH_UNSAFE",
) -> Path:
    """Resolve a path under base, rejecting traversal and symlink escapes."""

    root = Path(base).resolve()
    candidate_raw = root
    for part in parts:
        if not isinstance(part, str) or not part:
            raise ConsoleSecurityError(error_code, "Path part must be a non-empty string.", 400)
        if part.startswith(("/", "\\")) or UNSAFE_PATH_CHARS.search(part):
            raise ConsoleSecurityError(error_code, "Path part is absolute or contains unsafe characters.", 400)
        piece_parts = part.split("/")
        if any(piece in {"", ".", ".."} for piece in piece_parts):
            raise ConsoleSecurityError(error_code, "Path traversal is not allowed.", 400)
        candidate_raw = candidate_raw.joinpath(*piece_parts)
    resolved = candidate_raw.resolve()
    if not resolved.is_relative_to(root):
        raise ConsoleSecurityError(error_code, "Path escapes the permitted root directory.", 400)
    if reject_symlink:
        current = root
        for piece in candidate_raw.relative_to(root).parts:
            current = current / piece
            if current.is_symlink():
                raise ConsoleSecurityError(error_code, "Symlinks are not allowed in private paths.", 400)
    return resolved


def redact_text(value: Any, *, limit: int = 500) -> str:
    """Redact credential-like values and bound text before logging or display."""

    text = str(value)
    for pattern in CREDENTIAL_VALUE_PATTERNS:
        if pattern.pattern.startswith("https?://"):
            text = pattern.sub("https://[redacted]@", text)
        else:
            text = pattern.sub("[redacted-credential]", text)
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def redact_mapping(value: Any, *, depth: int = 0) -> Any:
    """Return a deep copy with sensitive keys and credential-like values redacted."""

    if depth > 6:
        return "[truncated]"
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(fragment in lowered for fragment in SENSITIVE_DETAIL_KEY_FRAGMENTS):
                cleaned[str(key)] = "[redacted]"
            else:
                cleaned[str(key)] = redact_mapping(item, depth=depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [redact_mapping(item, depth=depth + 1) for item in value[:100]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(value)


class ConsoleRequestGuardMiddleware:
    """ASGI middleware for Host validation and bounded request bodies."""

    def __init__(
        self,
        app: Any,
        *,
        allowed_hosts: set[str],
        expected_port: int | None,
        max_body_bytes: int = MAX_REQUEST_BYTES,
    ) -> None:
        self.app = app
        self.allowed_hosts = set(allowed_hosts)
        self.expected_port = expected_port
        self.max_body_bytes = int(max_body_bytes)

    @staticmethod
    async def _send_error(send: Any, status: int, code: str, message: str) -> None:
        import json

        body = json.dumps({"code": code, "message": message}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"cache-control", b"no-store, private, max-age=0"),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
            (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {}
        for name, value in scope.get("headers") or []:
            key = name.decode("latin-1").lower()
            if key not in headers:
                headers[key] = value.decode("latin-1")
        host_header = headers.get("host")
        ok, reason = validate_host_header(
            host_header,
            allowed_hosts=self.allowed_hosts,
            expected_port=self.expected_port,
        )
        if not ok:
            await self._send_error(
                send,
                421,
                "HOST_INVALID",
                "The request Host header is not an allowed local console address.",
            )
            return
        raw_length = headers.get("content-length")
        if raw_length is not None:
            try:
                length = int(raw_length)
            except ValueError:
                await self._send_error(send, 400, "CONTENT_LENGTH_INVALID", "Content-Length header is invalid.")
                return
            if length < 0:
                await self._send_error(send, 400, "CONTENT_LENGTH_INVALID", "Content-Length header is invalid.")
                return
            if length > self.max_body_bytes:
                await self._send_error(
                    send,
                    413,
                    "REQUEST_TOO_LARGE",
                    "The request body exceeds the local console size limit.",
                )
                return
        received = 0
        response_started = False

        async def send_wrapped(message: dict[str, Any]) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body") or b""
                received += len(body)
                if received > self.max_body_bytes:
                    raise PayloadTooLargeError
            return message

        try:
            await self.app(scope, limited_receive, send_wrapped)
        except PayloadTooLargeError:
            if not response_started:
                await self._send_error(
                    send,
                    413,
                    "REQUEST_TOO_LARGE",
                    "The request body exceeds the local console size limit.",
                )


__all__ = [
    "CREDENTIAL_FIELD_FRAGMENTS",
    "CREDENTIAL_VALUE_PATTERNS",
    "ConsoleRequestGuardMiddleware",
    "ConsoleSecurityError",
    "LOCAL_TEST_HOST_NAMES",
    "MAX_REQUEST_BYTES",
    "MAX_TEXT_FIELD_CHARS",
    "PayloadTooLargeError",
    "ROLE_LABELS",
    "ROLE_PERMISSIONS",
    "SAFE_FILENAME_PATTERN",
    "SENSITIVE_DETAIL_KEY_FRAGMENTS",
    "SESSION_COOKIE_NAME",
    "SESSION_MAX_AGE_SECONDS",
    "allowed_host_names",
    "build_session",
    "identify_role",
    "redact_mapping",
    "redact_text",
    "reject_credential_fields",
    "request_origin_matches",
    "require_csrf",
    "require_permission",
    "require_same_origin",
    "resolve_within_root",
    "safe_filename",
    "safe_relative_path",
    "session_has_permission",
    "sign_session",
    "validate_host_header",
    "verify_session",
]
