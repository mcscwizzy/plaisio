"""Security helpers for PRI3 podcast discovery and authorized acquisition.

The helpers enforce HTTPS-only official hosts, redirect validation, public
network destinations, safe XML parsing, and bounded content sizes. They do not
perform network requests themselves; ``fetching.py`` composes them into the
safe fetcher with an injectable transport so tests can use mocked responses.
"""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import socket
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import unquote, urljoin, urlparse
import xml.etree.ElementTree as ET
from xml.parsers import expat

DEFAULT_MAX_XML_BYTES = 2_000_000
DEFAULT_MAX_XML_DEPTH = 64


class SecurityError(Exception):
    """Raised when an input violates a PRI3 security boundary."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


class FetchError(Exception):
    """Raised for fetch transport, HTTP, and security failures.

    ``kind`` is one of ``transient``, ``permanent``, ``auth``, ``usage_limit``,
    ``unsafe``, ``oversized``, ``unsupported``, or ``parse``. Authentication and
    usage-limit errors are never retried and pause processing.
    """

    def __init__(
        self,
        code: str,
        kind: str,
        message: str,
        *,
        retryable: bool = False,
        status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind
        self.message = message
        self.retryable = retryable
        self.status = status
        self.details = details or {}

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "kind": self.kind,
            "message": self.message,
        }
        if self.status is not None:
            payload["status"] = self.status
        if self.details:
            payload["details"] = self.details
        return payload


@dataclass(frozen=True)
class TransportResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


def normalize_hostname(host: Any) -> str | None:
    if not isinstance(host, str) or not host.strip():
        return None
    value = host.strip().lower()
    if value.endswith("."):
        value = value[:-1]
    if not value or "/" in value or "\\" in value or ":" in value or "@" in value:
        return None
    return value


def _is_forbidden_hostname(hostname: str) -> bool:
    if hostname in {"localhost", "localhost.localdomain"}:
        return True
    if hostname.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return True
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        return True
    except ValueError:
        return False


def is_public_ip(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address.strip("[]"))
    except ValueError:
        return False
    return not (
        parsed.is_private
        or parsed.is_loopback
        or parsed.is_link_local
        or parsed.is_reserved
        or parsed.is_multicast
        or parsed.is_unspecified
    ) and parsed.is_global


def default_resolver(hostname: str) -> list[str]:
    """Resolve a hostname to IP address strings for public-destination checks."""

    infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0] not in addresses:
            addresses.append(str(sockaddr[0]))
    return addresses


def validate_url(
    url: Any,
    allowed_hosts: Iterable[str],
    *,
    require_https: bool = True,
    allow_query: bool = True,
) -> str:
    """Validate a URL against the source allowlist and URL safety rules.

    Returns the validated URL. Raises ``SecurityError`` with stable codes.
    IP literals, localhost/internal names, credentials, unsafe schemes, and
    filesystem traversal patterns are always rejected.
    """

    if not isinstance(url, str) or not url.strip():
        raise SecurityError("URL_INVALID", "URL must be a non-empty string.")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in url):
        raise SecurityError("URL_INVALID", "URL contains control characters.")
    if url != url.strip() or any(char.isspace() for char in url):
        raise SecurityError("URL_INVALID", "URL must not contain whitespace.")
    try:
        parsed = urlparse(url)
        parsed_hostname = parsed.hostname
        parsed_port = parsed.port
    except ValueError as exc:
        raise SecurityError("URL_INVALID", "URL has an invalid host or port.") from exc
    if require_https and parsed.scheme != "https":
        raise SecurityError("URL_NOT_HTTPS", "Only HTTPS URLs are allowed.", url=url)
    if not require_https and parsed.scheme not in {"https", "http"}:
        raise SecurityError("URL_NOT_HTTPS", "Only HTTPS URLs are allowed.", url=url)
    if parsed.username is not None or parsed.password is not None:
        raise SecurityError("URL_CREDENTIALS_NOT_ALLOWED", "URL credentials are not allowed.")
    hostname = normalize_hostname(parsed_hostname)
    if hostname is None:
        raise SecurityError("URL_INVALID", "URL has no valid hostname.")
    if "%" in hostname or "[" in hostname or "]" in hostname:
        raise SecurityError("URL_INVALID", "URL hostname contains unsafe characters.")
    if parsed_port not in {None, 443} and parsed.scheme == "https":
        raise SecurityError("URL_PORT_NOT_ALLOWED", "Only the default HTTPS port is allowed.")
    if _is_forbidden_hostname(hostname):
        raise SecurityError(
            "URL_PRIVATE_NETWORK",
            "Private, loopback, local, and IP-literal destinations are not allowed.",
            host=hostname,
        )
    allowed = {normalize_hostname(host) for host in allowed_hosts}
    allowed.discard(None)
    if hostname not in allowed:
        raise SecurityError(
            "URL_HOST_NOT_ALLOWED",
            "URL host is not in the source official_hosts allowlist.",
            host=hostname,
        )
    raw_path = parsed.path or "/"
    decoded_path = unquote(raw_path)
    if "\\" in decoded_path or "%" in decoded_path:
        raise SecurityError("URL_PATH_UNSAFE", "URL path contains an unsafe escape or backslash.")
    for segment in decoded_path.split("/"):
        if segment == "..":
            raise SecurityError("URL_PATH_UNSAFE", "URL path traversal is not allowed.")
    if not allow_query and parsed.query:
        raise SecurityError("URL_INVALID", "URL query is not allowed for this input.")
    return url


def resolve_public_addresses(
    hostname: str,
    *,
    resolver: Callable[[str], list[str]] | None = None,
) -> list[str]:
    """Resolve a hostname and require every result to be a public address.

    DNS failures are raised as ``OSError`` so the fetcher can classify them as
    transient network errors. Private results raise ``SecurityError``.
    """

    if resolver is None:
        addresses = default_resolver(hostname)
    else:
        addresses = list(resolver(hostname))
    if not addresses:
        raise OSError(f"Host {hostname!r} did not resolve to an address.")
    if any(not is_public_ip(address) for address in addresses):
        raise SecurityError(
            "URL_PRIVATE_NETWORK",
            "Hostname resolves to a private or non-public network address.",
            host=hostname,
            addresses=addresses,
        )
    return addresses


def safe_join(base: Any, *parts: str, error_code: str = "STATE_PATH_UNSAFE") -> Any:
    """Join safe relative path parts and reject traversal or escapes."""

    from pathlib import Path

    root = Path(base).resolve()
    candidate = root
    for part in parts:
        if not isinstance(part, str) or not part:
            raise SecurityError(error_code, "Path part must be a non-empty string.")
        if part.startswith(("/", "\\")) or "\\" in part or "\x00" in part:
            raise SecurityError(error_code, "Path part is absolute or contains unsafe characters.")
        piece = Path(part)
        if piece.is_absolute() or any(segment in {"..", "."} for segment in piece.parts):
            raise SecurityError(error_code, "Path traversal is not allowed.")
        candidate = candidate / piece
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise SecurityError(error_code, "Path escapes the permitted root directory.")
    return resolved


def resolve_relative_file(base: Any, relative: str, *, error_code: str = "PATH_UNSAFE") -> Any:
    """Resolve a repository-relative file path with traversal protection."""

    from pathlib import Path

    if not isinstance(relative, str) or not relative.strip():
        raise SecurityError(error_code, "Relative path must be a non-empty string.")
    if relative.startswith(("/", "\\")) or "\\" in relative or "\x00" in relative:
        raise SecurityError(error_code, "Path must be relative and use forward slashes.")
    root = Path(base).resolve()
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        raise SecurityError(error_code, "Path escapes the permitted root directory.")
    return candidate


def parse_xml_safely(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_XML_BYTES,
    max_depth: int = DEFAULT_MAX_XML_DEPTH,
) -> ET.Element:
    """Parse XML with entity and DTD protections and bounded size/depth.

    DOCTYPE declarations, entity declarations, external entity references, and
    parameter entity parsing are rejected. This avoids XXE and entity expansion
    attacks without adding an external dependency.
    """

    if not isinstance(data, (bytes, bytearray)):
        raise SecurityError("XML_UNSAFE", "XML input must be bytes.")
    if len(data) > max_bytes:
        raise SecurityError(
            "FETCH_RESPONSE_TOO_LARGE",
            "XML document exceeds the configured size limit.",
            byte_size=len(data),
            max_bytes=max_bytes,
        )
    if not data.strip():
        raise SecurityError("XML_UNSAFE", "XML document is empty.")
    builder = ET.TreeBuilder()
    depth = 0

    def reject_doctype(*args: Any, **kwargs: Any) -> None:
        raise SecurityError("XML_UNSAFE", "DOCTYPE declarations are not allowed in feed XML.")

    def reject_entity(*args: Any, **kwargs: Any) -> None:
        raise SecurityError("XML_UNSAFE", "ENTITY declarations are not allowed in feed XML.")

    def reject_external(*args: Any, **kwargs: Any) -> int:
        raise SecurityError("XML_UNSAFE", "External entity references are not allowed in feed XML.")

    def start(name: str, attrs: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if depth > max_depth:
            raise SecurityError("XML_UNSAFE", "XML nesting exceeds the configured depth limit.")
        builder.start(name, attrs)

    def end(name: str) -> None:
        nonlocal depth
        builder.end(name)
        depth -= 1

    def data_handler(text: str) -> None:
        builder.data(text)

    parser = expat.ParserCreate()
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data_handler
    parser.StartDoctypeDeclHandler = reject_doctype
    parser.EntityDeclHandler = reject_entity
    parser.ExternalEntityRefHandler = reject_external
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    try:
        parser.Parse(data, True)
    except SecurityError:
        raise
    except (expat.ExpatError, ET.ParseError, ValueError) as exc:
        raise SecurityError("XML_UNSAFE", "Malformed XML input.", error=type(exc).__name__) from exc
    root = builder.close()
    if root is None:
        raise SecurityError("XML_UNSAFE", "XML document has no root element.")
    return root


def resolve_redirect(base_url: str, location: str) -> str:
    if not isinstance(location, str) or not location.strip():
        raise SecurityError("FETCH_REDIRECT_BLOCKED", "Redirect response has no Location header.")
    return urljoin(base_url, location.strip())


__all__ = [
    "DEFAULT_MAX_XML_BYTES",
    "DEFAULT_MAX_XML_DEPTH",
    "FetchError",
    "SecurityError",
    "TransportResponse",
    "default_resolver",
    "is_public_ip",
    "normalize_hostname",
    "parse_xml_safely",
    "resolve_public_addresses",
    "resolve_redirect",
    "resolve_relative_file",
    "safe_join",
    "validate_url",
]
