"""Baseline local session, CSRF, origin, and permission checks for PRI7.

State-changing requests require a signed local session, matching CSRF token,
and same-origin Origin/Referer header. Worker/admin actions and human review,
rights, and publication actions use separate permission sets.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Mapping
from urllib.parse import urlsplit

SESSION_COOKIE_NAME = "research_console_session"
SESSION_MAX_AGE_SECONDS = 12 * 60 * 60
ROLE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "operator": ("view", "worker"),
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


__all__ = [
    "CREDENTIAL_FIELD_FRAGMENTS",
    "ConsoleSecurityError",
    "ROLE_LABELS",
    "ROLE_PERMISSIONS",
    "SESSION_COOKIE_NAME",
    "SESSION_MAX_AGE_SECONDS",
    "build_session",
    "identify_role",
    "reject_credential_fields",
    "request_origin_matches",
    "require_csrf",
    "require_permission",
    "require_same_origin",
    "session_has_permission",
    "sign_session",
    "verify_session",
]
