"""Generic podcast source adapter interface and reusable RSS/HTML adapter.

PRI3 provides discovery, metadata verification, and transcript reference
resolution through one adapter contract. The generic adapter contains no
site-specific rules: it reads RSS/Atom feeds and official HTML archive/episode
pages with safe parsers and strict official-host URL checks. The Naked Bible
compatibility adapter remains read-only and uses the existing archive paths.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import re
from typing import Any, Mapping
from urllib.parse import urljoin, urlparse

from .fetching import SafeFetcher
from .fingerprints import episode_fingerprint
from .identifiers import canonical_episode_url
from .security import SecurityError, parse_xml_safely, validate_url
from .validators import load_source_episodes, validate_episode

FEED_CONTENT_TYPES = {
    "application/rss+xml",
    "application/atom+xml",
    "application/xml",
    "text/xml",
    "text/html",
}
HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
TRANSCRIPT_LINK_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
IGNORED_ARCHIVE_EXTENSIONS = {
    ".xml", ".rss", ".atom", ".pdf", ".mp3", ".m4a", ".mp4", ".wav", ".ogg",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".css", ".js", ".json",
}
TIMESTAMP_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AdapterError(Exception):
    """Raised for adapter configuration, parse, and malformed content errors."""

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


@dataclass
class DiscoveryResult:
    episodes: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    fetched_urls: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()


def _child_text(element: Any, local_name: str) -> str | None:
    for child in list(element):
        if _local_name(child.tag) == local_name:
            text = "".join(child.itertext()).strip()
            return text or None
    return None


def _find_child(element: Any, local_name: str) -> Any | None:
    for child in list(element):
        if _local_name(child.tag) == local_name:
            return child
    return None


def _parse_publication_date(value: str | None) -> str | None:
    if not value:
        return None
    text = value.strip()
    if ISO_DATE_RE.fullmatch(text[:10]):
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError:
            return None
    try:
        parsed = parsedate_to_datetime(text)
        if parsed is None:
            return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc)
        return parsed.date().isoformat()
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        parsed_iso = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed_iso.date().isoformat()
    except ValueError:
        return None


def parse_timestamp_to_seconds(value: str) -> int | None:
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) not in {2, 3} or any(not part.isdigit() for part in parts):
        return None
    numbers = [int(part) for part in parts]
    if len(numbers) == 2:
        minutes, seconds = numbers
        if seconds >= 60:
            return None
        return minutes * 60 + seconds
    hours, minutes, seconds = numbers
    if minutes >= 60 or seconds >= 60:
        return None
    return hours * 3600 + minutes * 60 + seconds


def _parse_duration(value: str | None) -> tuple[int | None, str | None]:
    if not value:
        return None, None
    text = value.strip()
    if text.isdigit():
        seconds = int(text)
        return (seconds if seconds > 0 else None), text
    seconds_value = parse_timestamp_to_seconds(text)
    if seconds_value is not None:
        return (seconds_value if seconds_value > 0 else None), text
    return None, text


def _parse_nonnegative_int(value: str | None) -> int | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or not text.isdigit():
        return None
    number = int(text)
    return number if number >= 0 else None


def _normalize_space(value: Any) -> str:
    return " ".join(str(value or "").split())


def _text_excerpt(value: Any, limit: int = 120) -> str:
    text = _normalize_space(value)
    return text[:limit]


class _ArchiveHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attr_map = {key.lower(): (value or "") for key, value in attrs}
        self._current = {"href": attr_map.get("href", ""), "text": "", "data-guid": attr_map.get("data-guid", "")}

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._current["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._current is not None:
            self.links.append(self._current)
            self._current = None

    def close(self) -> None:
        super().close()
        if self._current is not None:
            self.links.append(self._current)
            self._current = None


def parse_html_archive(
    data: bytes,
    *,
    base_url: str,
    official_hosts: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract official episode links from an archive HTML page."""

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AdapterError("FETCH_PARSE_ERROR", "Archive HTML is not valid UTF-8.", error=type(exc).__name__) from exc
    parser = _ArchiveHTMLParser()
    parser.feed(text)
    parser.close()
    episodes: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for link in parser.links:
        href = (link.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        absolute = urljoin(base_url, href)
        try:
            validated = validate_url(absolute, official_hosts)
        except SecurityError as exc:
            rejected.append({
                "code": exc.code,
                "message": exc.message,
                "link": href,
                "field": "archive_episode_url",
            })
            continue
        parsed = urlparse(validated)
        path = parsed.path or ""
        lowered_path = path.lower()
        if any(lowered_path.endswith(extension) for extension in IGNORED_ARCHIVE_EXTENSIONS):
            continue
        segments = [segment for segment in lowered_path.split("/") if segment]
        if not any("episode" in segment for segment in segments):
            continue
        canonical = canonical_episode_url(validated)
        if canonical in seen_urls:
            continue
        title = _normalize_space(link.get("text"))
        if not title:
            rejected.append({
                "code": "DISCOVERY_TITLE_MISSING",
                "message": "Archive episode link has no observable anchor text title.",
                "link": validated,
                "field": "title",
            })
            continue
        seen_urls.add(canonical)
        guid = (link.get("data-guid") or "").strip() or None
        episodes.append({
            "title": title,
            "episode_url": validated,
            "source_guid": guid,
            "publication_date": None,
            "media_url": None,
            "duration_seconds": None,
            "duration_text": None,
            "transcript_url": None,
            "discovery_source": "html_archive",
            "discovery_url": base_url,
        })
    return episodes, rejected


def parse_feed(
    data: bytes,
    *,
    source: Mapping[str, Any],
    feed_url: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse RSS 2.0 or Atom feed XML with safe XML and URL handling."""

    official_hosts = list(source.get("official_hosts") or [])
    root = parse_xml_safely(data)
    root_name = _local_name(root.tag)
    items: list[Any]
    feed_kind: str
    if root_name == "rss":
        channel = _find_child(root, "channel")
        if channel is None:
            raise AdapterError("FETCH_PARSE_ERROR", "RSS feed has no channel element.")
        items = [child for child in list(channel) if _local_name(child.tag) == "item"]
        feed_kind = "rss"
    elif root_name == "feed":
        items = [child for child in list(root) if _local_name(child.tag) == "entry"]
        feed_kind = "atom"
    else:
        raise AdapterError("FETCH_PARSE_ERROR", "Feed XML root element is not RSS or Atom.", root=root_name)
    episodes: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for item in items:
        title = _child_text(item, "title")
        if not title:
            rejected.append({"code": "DISCOVERY_TITLE_MISSING", "message": "Feed item is missing a title.", "field": "title"})
            continue
        link_value: str | None = None
        if feed_kind == "rss":
            link_value = _child_text(item, "link")
        else:
            for child in list(item):
                if _local_name(child.tag) != "link":
                    continue
                rel = (child.get("rel") or "alternate").lower()
                if rel == "alternate" or not child.get("rel"):
                    link_value = (child.get("href") or "").strip() or None
                    if link_value:
                        break
        if not link_value:
            rejected.append({
                "code": "DISCOVERY_LINK_MISSING",
                "message": "Feed item is missing an episode link.",
                "title": _text_excerpt(title),
                "field": "episode_url",
            })
            continue
        try:
            episode_url = validate_url(link_value, official_hosts)
        except SecurityError as exc:
            rejected.append({
                "code": exc.code,
                "message": exc.message,
                "title": _text_excerpt(title),
                "link": link_value,
                "field": "episode_url",
            })
            continue
        guid = _child_text(item, "guid") or _child_text(item, "id")
        if guid:
            guid = guid.strip()
        date_text = None
        if feed_kind == "rss":
            date_text = _child_text(item, "pubdate")
        else:
            date_text = _child_text(item, "published") or _child_text(item, "updated")
        publication_date = _parse_publication_date(date_text)
        duration_text_value = None
        for child in list(item):
            local = _local_name(child.tag)
            if local == "duration":
                duration_text_value = "".join(child.itertext()).strip() or None
                break
        duration_seconds, duration_text = _parse_duration(duration_text_value)
        season_number = _parse_nonnegative_int(_child_text(item, "season"))
        episode_number = _parse_nonnegative_int(_child_text(item, "episode"))

        media_url: str | None = None
        enclosure = _find_child(item, "enclosure")
        if enclosure is not None:
            raw_media = (enclosure.get("url") or "").strip() or None
            if raw_media:
                try:
                    media_url = validate_url(raw_media, official_hosts)
                except SecurityError as exc:
                    rejected.append({
                        "code": exc.code,
                        "message": exc.message,
                        "title": _text_excerpt(title),
                        "link": raw_media,
                        "field": "media_url",
                    })
        if media_url is None:
            content = _find_child(item, "content")
            if content is not None and content.get("url"):
                raw_media = content.get("url", "").strip()
                try:
                    media_url = validate_url(raw_media, official_hosts)
                except SecurityError as exc:
                    rejected.append({
                        "code": exc.code,
                        "message": exc.message,
                        "title": _text_excerpt(title),
                        "link": raw_media,
                        "field": "media_url",
                    })
        transcript_url: str | None = None
        transcript_element = _find_child(item, "transcript")
        if transcript_element is not None and transcript_element.get("url"):
            raw_transcript = transcript_element.get("url", "").strip()
            try:
                transcript_url = validate_url(raw_transcript, official_hosts)
            except SecurityError as exc:
                rejected.append({
                    "code": exc.code,
                    "message": exc.message,
                    "title": _text_excerpt(title),
                    "link": raw_transcript,
                    "field": "transcript_url",
                })
        episodes.append({
            "title": _normalize_space(title),
            "episode_url": episode_url,
            "source_guid": guid or None,
            "publication_date": publication_date,
            "media_url": media_url,
            "duration_seconds": duration_seconds,
            "duration_text": duration_text,
            "season_number": season_number,
            "episode_number": episode_number,
            "transcript_url": transcript_url,
            "discovery_source": "feed",
            "discovery_url": feed_url,
        })
    return episodes, rejected


def _merge_candidates(
    feed_candidates: list[dict[str, Any]],
    html_candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for candidate in list(feed_candidates) + list(html_candidates):
        canonical_url = canonical_episode_url(candidate.get("episode_url"))
        guid = candidate.get("source_guid")
        match = None
        for existing in merged:
            existing_url = canonical_episode_url(existing.get("episode_url"))
            existing_guid = existing.get("source_guid")
            if guid and existing_guid and guid == existing_guid:
                match = existing
                break
            # Two candidates with distinct non-empty GUIDs are distinct episodes
            # even when the feed reuses one generic site link for every item.
            if guid and existing_guid and guid != existing_guid:
                continue
            if canonical_url and existing_url and canonical_url == existing_url:
                match = existing
                break
        if match is None:
            merged.append(dict(candidate))
            continue
        for key, value in candidate.items():
            if key in {"discovery_source", "discovery_url"}:
                continue
            if match.get(key) in {None, ""} and value not in {None, ""}:
                match[key] = value
        if candidate.get("discovery_source") and candidate.get("discovery_source") not in str(match.get("discovery_source")):
            match["discovery_source"] = f"{match.get('discovery_source')}+{candidate.get('discovery_source')}"
        if candidate.get("discovery_url"):
            match.setdefault("discovery_urls", [])
            if isinstance(match["discovery_urls"], list) and candidate["discovery_url"] not in match["discovery_urls"]:
                match["discovery_urls"].append(candidate["discovery_url"])
    merged.sort(key=lambda item: (str(item.get("source_guid") or ""), str(canonical_episode_url(item.get("episode_url")) or "")))
    return merged


class _EpisodeMetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title_parts: list[str] = []
        self.in_title = False
        self.time_datetimes: list[str] = []
        self.transcript_links: list[str] = []
        self.audio_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        attr_map = {key.lower(): (value or "") for key, value in attrs}
        if lower == "title":
            self.in_title = True
        elif lower == "meta":
            key = (attr_map.get("property") or attr_map.get("name") or attr_map.get("itemprop") or "").lower().strip()
            if key and key not in self.meta:
                self.meta[key] = attr_map.get("content", "")
        elif lower == "time":
            if attr_map.get("datetime"):
                self.time_datetimes.append(attr_map["datetime"])
        elif lower == "link":
            rel = attr_map.get("rel", "").lower()
            if "transcript" in rel and attr_map.get("href"):
                self.transcript_links.append(attr_map["href"])
        elif lower == "a":
            href = attr_map.get("href", "")
            rel = attr_map.get("rel", "").lower()
            if href and ("transcript" in rel or "data-transcript" in attr_map):
                self.transcript_links.append(href)
        if lower in {"meta", "link"}:
            key = (attr_map.get("property") or attr_map.get("name") or "").lower()
            if key in {"og:audio", "og:audio:url", "twitter:player:stream"} and attr_map.get("content"):
                self.audio_links.append(attr_map["content"])

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self.in_title = False


def parse_episode_html(data: bytes) -> dict[str, Any]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AdapterError("FETCH_PARSE_ERROR", "Episode HTML is not valid UTF-8.", error=type(exc).__name__) from exc
    parser = _EpisodeMetadataParser()
    parser.feed(text)
    parser.close()
    title = _normalize_space(parser.meta.get("og:title") or parser.meta.get("twitter:title") or "".join(parser.title_parts))
    raw_date = (
        parser.meta.get("article:published_time")
        or parser.meta.get("datepublished")
        or (parser.time_datetimes[0] if parser.time_datetimes else "")
    )
    publication_date = _parse_publication_date(raw_date) if raw_date else None
    duration_raw = parser.meta.get("duration-seconds") or parser.meta.get("duration")
    duration_seconds: int | None = None
    if duration_raw:
        if duration_raw.strip().isdigit():
            candidate = int(duration_raw.strip())
            duration_seconds = candidate if candidate > 0 else None
        else:
            parsed_duration = parse_timestamp_to_seconds(duration_raw.strip())
            duration_seconds = parsed_duration if parsed_duration and parsed_duration > 0 else None
    return {
        "title": title or None,
        "publication_date": publication_date,
        "duration_seconds": duration_seconds,
        "transcript_links": parser.transcript_links,
        "audio_links": parser.audio_links,
    }


def _default_episode_record(
    *,
    source: Mapping[str, Any],
    candidate: Mapping[str, Any],
    episode_id: str,
) -> dict[str, Any]:
    transcript_policy = source.get("transcript") if isinstance(source.get("transcript"), Mapping) else {}
    locator_types = list(transcript_policy.get("locator_types") or ["paragraph", "chunk"])
    transcript_url = candidate.get("transcript_url")
    availability = "linked_unchecked" if transcript_url else "not_linked"
    series = (source.get("podcast") or {}).get("series") or []
    series_id = series[0].get("series_id") if series else None
    record: dict[str, Any] = {
        "schema_version": "1.0",
        "episode_id": episode_id,
        "series_id": candidate.get("series_id") or series_id,
        "season_number": candidate.get("season_number"),
        "episode_number": candidate.get("episode_number"),
        "title": candidate.get("title"),
        "publication_date": candidate.get("publication_date"),
        "episode_url": candidate.get("episode_url"),
        "media_url": candidate.get("media_url"),
        "duration_seconds": candidate.get("duration_seconds"),
        "duration_text": candidate.get("duration_text"),
        "source_guid": candidate.get("source_guid"),
        "identity_aliases": list(candidate.get("identity_aliases") or []),
        "speakers": list(candidate.get("speakers") or []),
        "contributors": list(candidate.get("contributors") or []),
        "transcript": {
            "availability": availability,
            "official_url": transcript_url,
            "locator_types": locator_types,
            "authorized_source_reference": None,
        },
        "source_accessibility": candidate.get("source_accessibility") or "unchecked",
        "metadata_verification_status": "unverified",
        "verification_sources": [],
        "verified_at": None,
        "revision": 1,
    }
    record["source_record_sha256"] = episode_fingerprint(record)
    return record


class SourceAdapter:
    """Generic adapter contract for PRI3 discovery and metadata verification."""

    adapter_id = ""
    version = "1.0"

    def discover(
        self,
        source: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        base_dir: Any = None,
    ) -> DiscoveryResult:
        raise NotImplementedError

    def verify_metadata(
        self,
        source: Mapping[str, Any],
        episode: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        clock: Any = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


class GenericRssHtmlAdapter(SourceAdapter):
    adapter_id = "generic-rss-html"
    version = "1.0"

    def discover(
        self,
        source: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        base_dir: Any = None,
    ) -> DiscoveryResult:
        if fetcher is None:
            raise AdapterError("FETCHER_REQUIRED", "Discovery requires a safe fetcher.")
        official_hosts = list(source.get("official_hosts") or [])
        podcast = source.get("podcast") if isinstance(source.get("podcast"), Mapping) else {}
        feed_url = podcast.get("rss_feed_url")
        website_url = podcast.get("official_website")
        feed_candidates: list[dict[str, Any]] = []
        html_candidates: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        fetched_urls: list[str] = []
        warnings: list[str] = []
        if isinstance(feed_url, str) and feed_url:
            try:
                validated_feed = validate_url(feed_url, official_hosts)
            except SecurityError as exc:
                raise AdapterError(exc.code, exc.message, field="podcast.rss_feed_url") from exc
            result = fetcher.fetch(validated_feed, allowed_hosts=official_hosts, allowed_content_types=FEED_CONTENT_TYPES)
            fetched_urls.append(result.final_url)
            try:
                parsed_feed, feed_rejected = parse_feed(result.body, source=source, feed_url=result.final_url)
            except SecurityError as exc:
                raise AdapterError(exc.code, exc.message, url=result.final_url) from exc
            feed_candidates.extend(parsed_feed)
            rejected.extend(feed_rejected)
        if isinstance(website_url, str) and website_url:
            try:
                validated_website = validate_url(website_url, official_hosts)
            except SecurityError as exc:
                raise AdapterError(exc.code, exc.message, field="podcast.official_website") from exc
            result = fetcher.fetch(
                validated_website,
                allowed_hosts=official_hosts,
                allowed_content_types=HTML_CONTENT_TYPES,
            )
            fetched_urls.append(result.final_url)
            try:
                parsed_html, html_rejected = parse_html_archive(
                    result.body,
                    base_url=result.final_url,
                    official_hosts=official_hosts,
                )
            except AdapterError:
                raise
            html_candidates.extend(parsed_html)
            rejected.extend(html_rejected)
        merged = _merge_candidates(feed_candidates, html_candidates)
        return DiscoveryResult(
            episodes=merged,
            rejected=rejected,
            fetched_urls=fetched_urls,
            warnings=warnings,
        )

    def verify_metadata(
        self,
        source: Mapping[str, Any],
        episode: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        clock: Any = None,
    ) -> dict[str, Any]:
        if fetcher is None:
            raise AdapterError("FETCHER_REQUIRED", "Metadata verification requires a safe fetcher.")
        official_hosts = list(source.get("official_hosts") or [])
        episode_url = validate_url(episode.get("episode_url"), official_hosts)
        result = fetcher.fetch(
            episode_url,
            allowed_hosts=official_hosts,
            allowed_content_types=HTML_CONTENT_TYPES,
        )
        page = parse_episode_html(result.body)
        updated = dict(episode)
        transcript = dict(updated.get("transcript") or {})
        conflicts: list[dict[str, Any]] = []
        matched_fields: list[str] = []
        verified_fields: list[str] = []
        now_value = clock() if callable(clock) else datetime.now(timezone.utc)
        if isinstance(now_value, str):
            verified_date = now_value[:10]
        else:
            if now_value.tzinfo is None:
                now_value = now_value.replace(tzinfo=timezone.utc)
            verified_date = now_value.astimezone(timezone.utc).date().isoformat()

        page_title = page.get("title")
        if page_title:
            if _normalize_space(page_title).lower() == _normalize_space(updated.get("title")).lower():
                matched_fields.append("title")
            else:
                conflicts.append({
                    "field": "title",
                    "observed": updated.get("title"),
                    "page": page_title,
                })

        page_date = page.get("publication_date")
        if page_date:
            if updated.get("publication_date") is None:
                updated["publication_date"] = page_date
            elif updated.get("publication_date") != page_date:
                conflicts.append({
                    "field": "publication_date",
                    "observed": updated.get("publication_date"),
                    "page": page_date,
                })
            else:
                matched_fields.append("publication_date")

        page_duration = page.get("duration_seconds")
        if page_duration:
            if updated.get("duration_seconds") is None:
                updated["duration_seconds"] = page_duration
            elif updated.get("duration_seconds") != page_duration:
                conflicts.append({
                    "field": "duration_seconds",
                    "observed": updated.get("duration_seconds"),
                    "page": page_duration,
                })
            else:
                matched_fields.append("duration_seconds")

        for raw_link in page.get("transcript_links") or []:
            absolute = urljoin(result.final_url, raw_link)
            try:
                validated_transcript = validate_url(absolute, official_hosts)
            except SecurityError as exc:
                conflicts.append({
                    "field": "transcript.official_url",
                    "code": exc.code,
                    "page": raw_link,
                })
                continue
            if not transcript.get("official_url"):
                transcript["official_url"] = validated_transcript
                if transcript.get("availability") in {None, "not_linked"}:
                    transcript["availability"] = "linked_unchecked"
                verified_fields.append("transcript.official_url")
            elif transcript.get("official_url") == validated_transcript:
                verified_fields.append("transcript.official_url")
            break

        for raw_link in page.get("audio_links") or []:
            absolute = urljoin(result.final_url, raw_link)
            try:
                validated_audio = validate_url(absolute, official_hosts)
            except SecurityError as exc:
                conflicts.append({
                    "field": "media_url",
                    "code": exc.code,
                    "page": raw_link,
                })
                continue
            if not updated.get("media_url"):
                updated["media_url"] = validated_audio
            break

        updated["transcript"] = transcript
        updated["source_accessibility"] = "accessible"
        existing_sources = list(updated.get("verification_sources") or [])
        if result.final_url not in existing_sources:
            existing_sources.append(result.final_url)
        updated["verification_sources"] = existing_sources
        updated["verified_at"] = verified_date

        if conflicts:
            status = "partially_verified"
        elif len(matched_fields) >= 2:
            status = "verified"
        elif len(matched_fields) >= 1 or verified_fields:
            status = "partially_verified"
        else:
            status = "partially_verified"
        updated["metadata_verification_status"] = status

        before = {key: value for key, value in episode.items() if key != "source_record_sha256"}
        after = {key: value for key, value in updated.items() if key != "source_record_sha256"}
        if before != after and episode.get("source_record_sha256") is not None:
            updated["revision"] = int(episode.get("revision") or 1) + 1
        else:
            updated["revision"] = int(updated.get("revision") or 1)
        updated["source_record_sha256"] = episode_fingerprint(updated)
        errors = validate_episode(updated, source=source)
        if errors:
            raise AdapterError(
                "EPISODE_VALIDATION_FAILED",
                "Verified episode failed structural validation.",
                errors=errors,
            )
        return {
            "episode": updated,
            "metadata_verification_status": status,
            "matched_fields": matched_fields,
            "verified_fields": verified_fields,
            "conflicts": conflicts,
            "verification_sources": existing_sources,
            "fetched_url": result.final_url,
            "requested_url": episode_url,
            "redirects": list(result.redirects),
            "retrieval_time": result.retrieval_time,
            "http_status": result.status,
        }


class NakedBibleReadOnlyAdapter(SourceAdapter):
    """Read-only adapter preserving existing Naked Bible archive behavior."""

    adapter_id = "naked-bible-compatibility"
    version = "1.0"

    def discover(
        self,
        source: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        base_dir: Any = None,
    ) -> DiscoveryResult:
        from .validators import ROOT

        episodes = load_source_episodes(source, base_dir=base_dir or ROOT)
        candidates: list[dict[str, Any]] = []
        for episode in episodes:
            transcript = episode.get("transcript") if isinstance(episode.get("transcript"), Mapping) else {}
            candidates.append({
                "title": episode.get("title"),
                "episode_url": episode.get("episode_url"),
                "source_guid": episode.get("source_guid") or episode.get("episode_id"),
                "publication_date": episode.get("publication_date"),
                "media_url": episode.get("media_url"),
                "duration_seconds": episode.get("duration_seconds"),
                "duration_text": episode.get("duration_text"),
                "series_id": episode.get("series_id"),
                "season_number": episode.get("season_number"),
                "episode_number": episode.get("episode_number"),
                "speakers": episode.get("speakers"),
                "contributors": episode.get("contributors"),
                "transcript_url": transcript.get("official_url"),
                "source_accessibility": episode.get("source_accessibility"),
                "existing_episode": episode,
                "discovery_source": "naked_bible_archive_read_only",
                "discovery_url": None,
            })
        return DiscoveryResult(episodes=candidates, rejected=[], fetched_urls=[], warnings=[])

    def verify_metadata(
        self,
        source: Mapping[str, Any],
        episode: Mapping[str, Any],
        fetcher: SafeFetcher | None,
        *,
        clock: Any = None,
    ) -> dict[str, Any]:
        return {
            "episode": dict(episode),
            "metadata_verification_status": episode.get("metadata_verification_status", "unverified"),
            "matched_fields": [],
            "verified_fields": [],
            "conflicts": [],
            "verification_sources": list(episode.get("verification_sources") or []),
            "fetched_url": None,
            "requested_url": None,
            "redirects": [],
            "retrieval_time": None,
            "http_status": None,
            "read_only": True,
        }


def get_adapter(source: Mapping[str, Any]) -> SourceAdapter:
    adapter = source.get("adapter") if isinstance(source.get("adapter"), Mapping) else {}
    adapter_id = adapter.get("id")
    version = str(adapter.get("version") or "")
    if adapter_id == GenericRssHtmlAdapter.adapter_id:
        if version not in {"1.0"}:
            raise AdapterError("ADAPTER_UNSUPPORTED", "Unsupported generic adapter version.", version=version)
        return GenericRssHtmlAdapter()
    if adapter_id == NakedBibleReadOnlyAdapter.adapter_id:
        if version not in {"1.0"}:
            raise AdapterError("ADAPTER_UNSUPPORTED", "Unsupported Naked Bible adapter version.", version=version)
        return NakedBibleReadOnlyAdapter()
    raise AdapterError("ADAPTER_UNSUPPORTED", "Source adapter id is not supported.", adapter_id=adapter_id)


__all__ = [
    "AdapterError",
    "DiscoveryResult",
    "FEED_CONTENT_TYPES",
    "GenericRssHtmlAdapter",
    "HTML_CONTENT_TYPES",
    "NakedBibleReadOnlyAdapter",
    "SourceAdapter",
    "TRANSCRIPT_LINK_CONTENT_TYPES",
    "get_adapter",
    "parse_episode_html",
    "parse_feed",
    "parse_html_archive",
    "parse_timestamp_to_seconds",
]
