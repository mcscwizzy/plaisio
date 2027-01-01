"""Fail-closed PRI6 publication eligibility gate.

Every blocking condition has a stable machine-readable reason code. The gate is
deterministic and never mutates review, rights, or accepted observation data.
Human editorial approval must bind to the exact observation revision, content
hash, and provenance hash. Rights decisions are checked again at gate time.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from . import errors as E
from .identifiers import canonical_episode_url, is_hex64
from .review import (
    ALLOWED_CONFLICT_FOR_ELIGIBILITY,
    ALLOWED_DUPLICATE_FOR_ELIGIBILITY,
    ALLOWED_GROUNDING_FOR_ELIGIBILITY,
    EditorialReviewService,
    REVIEW_DECISIONS,
)
from .review_store import ReviewStore
from .rights import RightsService
from .validators import (
    PUBLIC_PUBLICATION_STATUSES,
    RELATIONSHIP_BASES,
    RELATIONSHIP_ROLES,
    RELATIONSHIP_TYPES,
    SPEAKER_ROLES,
    find_verbatim_overlap_hits,
    validate_observation,
)
from .workspace import ROOT, ResearchWorkspace

ELIGIBILITY_ENGINE_VERSION = "pri6-eligibility/1.0"
VERBATIM_WINDOW_WORDS = 12
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9']*")
PUBLIC_CHANNEL_PREFERENCE = ("eligible", "public_beta", "community_beta", "community_review")


class EligibilityError(Exception):
    """Structured PRI6 eligibility error."""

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


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _reason(code: str, message: str, **details: Any) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "message": message}
    if details:
        item["details"] = details
    return item


def _check(name: str, reasons: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "name": name,
        "passed": not reasons,
        "reason_codes": sorted({str(item["code"]) for item in reasons}),
        "reasons": reasons,
    }


def _observation_texts(observation: Mapping[str, Any]) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for field in ("observation", "historical_cultural_context", "evidence_boundary_note"):
        value = observation.get(field)
        if isinstance(value, str) and value:
            result.append((field, value))
    argument = observation.get("speaker_argument")
    if isinstance(argument, Mapping):
        summary = argument.get("summary")
        if isinstance(summary, str) and summary:
            result.append(("speaker_argument.summary", summary))
        for index, locator in enumerate(argument.get("source_locators") or []):
            if isinstance(locator, Mapping):
                excerpt = locator.get("excerpt")
                if isinstance(excerpt, str) and excerpt:
                    result.append((f"speaker_argument.source_locators[{index}].excerpt", excerpt))
    return result


def _choose_channel(source: Mapping[str, Any], requested: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    publication = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
    allowed = [
        str(channel)
        for channel in (publication.get("allowed_channels") or [])
        if isinstance(channel, str)
    ]
    public_allowed = [channel for channel in PUBLIC_CHANNEL_PREFERENCE if channel in allowed]
    reasons: list[dict[str, Any]] = []
    if not public_allowed:
        reasons.append(_reason(
            E.ELIGIBILITY_SOURCE_POLICY_DRAFT_ONLY,
            "Source publication policy allows no public channel.",
            allowed_channels=sorted(allowed),
        ))
        return None, reasons
    if requested is not None:
        if requested not in PUBLIC_PUBLICATION_STATUSES or requested not in allowed:
            reasons.append(_reason(
                E.ELIGIBILITY_PUBLICATION_CHANNEL_NOT_ALLOWED,
                "Requested publication channel is not allowed by source policy.",
                channel=requested,
                allowed_channels=sorted(allowed),
            ))
            return None, reasons
        return requested, reasons
    return public_allowed[0], reasons


def _official_hosts(source: Mapping[str, Any]) -> set[str]:
    return {
        str(host)
        for host in (source.get("official_hosts") or [])
        if isinstance(host, str) and host
    }


def _scripture_structure_reasons(observation: Mapping[str, Any]) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    relationships = observation.get("scripture_relationships")
    if not isinstance(relationships, list):
        return [_reason(E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID, "scripture_relationships must be an array.")]
    anchor_status = observation.get("anchor_status")
    if anchor_status in {"general_research", "withheld_no_supported_passage"}:
        return []
    if not relationships:
        reasons.append(_reason(
            E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
            "Anchored observations require at least one valid Scripture relationship.",
        ))
    primary_expected: set[str] = set()
    related_expected: set[str] = set()
    seen: set[str] = set()
    for index, relationship in enumerate(relationships):
        if not isinstance(relationship, Mapping):
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Scripture relationship must be an object.",
                index=index,
            ))
            continue
        reference = relationship.get("reference")
        if not _is_nonempty_str(reference):
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Scripture relationship requires a reference.",
                index=index,
            ))
        elif str(reference) in seen:
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Duplicate Scripture relationship reference.",
                reference=reference,
            ))
        else:
            seen.add(str(reference))
        role = relationship.get("role")
        if role not in RELATIONSHIP_ROLES:
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Invalid Scripture relationship role.",
                index=index,
            ))
        elif isinstance(reference, str):
            if role == "primary":
                primary_expected.add(reference)
            else:
                related_expected.add(reference)
        if relationship.get("relationship_type") not in RELATIONSHIP_TYPES:
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Invalid Scripture relationship_type.",
                index=index,
            ))
        if relationship.get("relationship_basis") not in RELATIONSHIP_BASES:
            reasons.append(_reason(
                E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
                "Invalid Scripture relationship_basis.",
                index=index,
            ))
    primary_actual = {str(item) for item in (observation.get("primary_scripture_references") or [])}
    related_actual = {str(item) for item in (observation.get("related_scripture_references") or [])}
    if primary_actual & related_actual:
        reasons.append(_reason(
            E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
            "A Scripture reference appears in both primary and related arrays.",
        ))
    if primary_actual != primary_expected or related_actual != related_expected:
        reasons.append(_reason(
            E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
            "Scripture arrays do not equal relationship role sets.",
            primary_expected=sorted(primary_expected),
            primary_actual=sorted(primary_actual),
            related_expected=sorted(related_expected),
            related_actual=sorted(related_actual),
        ))
    return reasons


def evaluate_observation_eligibility(
    observation: Mapping[str, Any],
    *,
    source: Mapping[str, Any],
    episode: Mapping[str, Any] | None,
    decision: Mapping[str, Any] | None = None,
    grounding: Mapping[str, Any] | None = None,
    rights: Mapping[str, Mapping[str, Any]] | None = None,
    duplicate_signals: Mapping[str, Any] | None = None,
    channel: str | None = None,
    transcript_words: list[str] | None = None,
    transcript_available: bool = True,
    structural_errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate every PRI6 publication gate condition for one observation."""

    from .review import observation_content_sha256, observation_provenance_sha256

    rights_map = dict(rights or {})
    signals = dict(duplicate_signals or {})
    structural = list(structural_errors or [])
    checks: list[dict[str, Any]] = []

    # 1. Editorial approval binding.
    approval_reasons: list[dict[str, Any]] = []
    decision_dict = dict(decision) if isinstance(decision, Mapping) else None
    if decision_dict is None:
        approval_reasons.append(_reason(E.ELIGIBILITY_APPROVAL_MISSING, "No editorial decision is recorded."))
    elif decision_dict.get("decision") != "approved":
        approval_reasons.append(_reason(
            E.ELIGIBILITY_APPROVAL_STATE_NOT_APPROVED,
            "Current editorial decision is not approved.",
            decision=decision_dict.get("decision"),
        ))
    else:
        if decision_dict.get("actor_kind") != "human" or not _is_nonempty_str(decision_dict.get("reviewer_id")):
            approval_reasons.append(_reason(
                E.ELIGIBILITY_REVIEWER_NOT_HUMAN,
                "Editorial approval is not bound to a human reviewer identity.",
            ))
        current_revision = observation.get("revision")
        content_sha = observation_content_sha256(observation)
        provenance_sha = observation_provenance_sha256(observation)
        if int(decision_dict.get("revision") or 0) != int(current_revision or 0):
            approval_reasons.append(_reason(
                E.ELIGIBILITY_APPROVAL_STALE_REVISION,
                "Approval was recorded for a different observation revision.",
                approved_revision=decision_dict.get("revision"),
                current_revision=current_revision,
            ))
        if str(decision_dict.get("content_sha256") or "") != content_sha:
            approval_reasons.append(_reason(
                E.ELIGIBILITY_APPROVAL_STALE_CONTENT,
                "Approval content hash does not match the current observation content.",
            ))
        if str(decision_dict.get("provenance_sha256") or "") != provenance_sha:
            approval_reasons.append(_reason(
                E.ELIGIBILITY_APPROVAL_STALE_PROVENANCE,
                "Approval provenance hash does not match the current observation provenance.",
            ))
    checks.append(_check("editorial_approval", approval_reasons))

    # 2. Structural validity and Scripture relationships.
    structural_reasons = [
        _reason(E.ELIGIBILITY_OBSERVATION_INVALID, "Observation failed structural validation.", errors=structural)
    ] if structural else []
    checks.append(_check("structural_validity", structural_reasons))
    scripture_reasons = _scripture_structure_reasons(observation)
    if structural and any(
        str(error.get("code") or "").startswith(("SCRIPTURE_", "RELATIONSHIP_"))
        for error in structural
        if isinstance(error, Mapping)
    ) and not scripture_reasons:
        scripture_reasons.append(_reason(
            E.ELIGIBILITY_SCRIPTURE_RELATIONSHIPS_INVALID,
            "Scripture validation reported relationship errors.",
        ))
    checks.append(_check("scripture_relationships", scripture_reasons))

    # 3. General research or unanchored drafts stay withheld.
    unanchored_reasons: list[dict[str, Any]] = []
    anchor_status = observation.get("anchor_status")
    if anchor_status in {"general_research", "withheld_no_supported_passage"}:
        unanchored_reasons.append(_reason(
            E.ELIGIBILITY_UNANCHORED_RECORD_WITHHELD,
            "General-research and unanchored drafts cannot enter a public artifact.",
            anchor_status=anchor_status,
        ))
    checks.append(_check("unanchored_withheld", unanchored_reasons))

    # 4. Grounding and reviewer disposition.
    grounding_reasons: list[dict[str, Any]] = []
    grounding_status = (
        str(grounding.get("automated_grounding_status") or "unverified")
        if isinstance(grounding, Mapping)
        else str(observation.get("source_grounding_status") or "unverified")
    )
    disposition = decision_dict.get("grounding_disposition") if decision_dict else None
    if grounding_status not in {"confirmed", "not_applicable"}:
        if disposition is None:
            grounding_reasons.append(_reason(
                E.ELIGIBILITY_GROUNDING_NOT_CONFIRMED,
                "Automated source grounding is not confirmed.",
                automated_grounding_status=grounding_status,
            ))
            grounding_reasons.append(_reason(
                E.ELIGIBILITY_GROUNDING_DISPOSITION_MISSING,
                "Invalid automated grounding requires a recorded reviewer disposition.",
            ))
        elif disposition not in ALLOWED_GROUNDING_FOR_ELIGIBILITY:
            grounding_reasons.append(_reason(
                E.ELIGIBILITY_GROUNDING_DISPOSITION_BLOCKING,
                "Recorded grounding disposition blocks publication.",
                grounding_disposition=disposition,
                automated_grounding_status=grounding_status,
            ))
    elif disposition is not None and disposition not in ALLOWED_GROUNDING_FOR_ELIGIBILITY:
        grounding_reasons.append(_reason(
            E.ELIGIBILITY_GROUNDING_DISPOSITION_BLOCKING,
            "Recorded grounding disposition blocks publication.",
            grounding_disposition=disposition,
        ))
    checks.append(_check("source_grounding", grounding_reasons))

    # 5. Current independent rights decisions.
    rights_reasons: list[dict[str, Any]] = []
    publication_decision = dict(rights_map.get("publication") or {})
    processing_decision = dict(rights_map.get("processing") or {})
    quotation_decision = dict(rights_map.get("quotation") or {})
    acquisition_decision = dict(rights_map.get("acquisition") or {})
    publication_status = str(publication_decision.get("status") or "unknown")
    if publication_status != "granted":
        if publication_status in {"unknown", "not_requested", "requested"}:
            code = E.ELIGIBILITY_RIGHTS_PUBLICATION_UNKNOWN
        elif publication_status == "denied":
            code = E.ELIGIBILITY_RIGHTS_PUBLICATION_DENIED
        else:
            code = E.ELIGIBILITY_RIGHTS_PUBLICATION_NOT_GRANTED
        rights_reasons.append(_reason(
            code,
            "Current publication rights authorization does not permit publication.",
            status=publication_status,
            source_of_decision=publication_decision.get("source_of_decision"),
            decision_id=publication_decision.get("decision_id"),
        ))
    anchor_derived = anchor_status not in {"general_research", "withheld_no_supported_passage"}
    provenance = observation.get("provenance") if isinstance(observation.get("provenance"), Mapping) else {}
    transcript_derived = bool(
        anchor_derived
        and (
            isinstance(provenance.get("transcript_sha256"), str)
            or observation.get("speaker_argument")
        )
    )
    if transcript_derived:
        processing_status = str(processing_decision.get("status") or "unknown")
        if processing_status != "granted":
            if processing_status in {"unknown", "not_requested", "requested"}:
                code = E.ELIGIBILITY_RIGHTS_PROCESSING_UNKNOWN
            elif processing_status == "denied":
                code = E.ELIGIBILITY_RIGHTS_PROCESSING_DENIED
            else:
                code = E.ELIGIBILITY_RIGHTS_PROCESSING_NOT_GRANTED
            rights_reasons.append(_reason(
                code,
                "Transcript-derived content requires a current granted processing decision.",
                status=processing_status,
                source_of_decision=processing_decision.get("source_of_decision"),
                decision_id=processing_decision.get("decision_id"),
            ))
    for dimension, candidate in (
        ("acquisition", acquisition_decision),
        ("processing", processing_decision),
        ("quotation", quotation_decision),
        ("publication", publication_decision),
    ):
        if candidate.get("status") == "not_applicable":
            if not _is_nonempty_str(candidate.get("notes")) and not _is_nonempty_str(candidate.get("evidence_ref")):
                rights_reasons.append(_reason(
                    E.ELIGIBILITY_RIGHTS_REASON_MISSING,
                    "Rights status not_applicable requires a recorded reason.",
                    dimension=dimension,
                ))
    checks.append(_check("current_authorization", rights_reasons))

    # 6. Quotation restrictions and verbatim overlap.
    quotation_reasons: list[dict[str, Any]] = []
    argument = observation.get("speaker_argument") if isinstance(observation.get("speaker_argument"), Mapping) else {}
    locators = [item for item in (argument.get("source_locators") or []) if isinstance(item, Mapping)]
    excerpts = [
        (index, locator)
        for index, locator in enumerate(locators)
        if _is_nonempty_str(locator.get("excerpt"))
    ]
    quotation_status = str(quotation_decision.get("status") or "unknown")
    transcript_policy = source.get("transcript") if isinstance(source.get("transcript"), Mapping) else {}
    max_quotation_words = transcript_policy.get("max_quotation_words")
    if not isinstance(max_quotation_words, int) or isinstance(max_quotation_words, bool):
        max_quotation_words = 0
    if excerpts:
        if quotation_status != "granted":
            quotation_reasons.append(_reason(
                E.ELIGIBILITY_QUOTATION_EXCERPT_WITHOUT_PERMISSION,
                "Quotation excerpt requires a current granted quotation decision.",
                status=quotation_status,
            ))
        else:
            for index, locator in excerpts:
                word_count = len(WORD_RE.findall(str(locator.get("excerpt") or "")))
                if word_count > max_quotation_words:
                    quotation_reasons.append(_reason(
                        E.ELIGIBILITY_QUOTATION_LIMIT_EXCEEDED,
                        "Quotation excerpt exceeds the configured word limit.",
                        locator_index=index,
                        word_count=word_count,
                        max_quotation_words=max_quotation_words,
                    ))
    if not transcript_available:
        quotation_reasons.append(_reason(
            E.ELIGIBILITY_TRANSCRIPT_UNAVAILABLE,
            "Transcript text is unavailable for verbatim overlap verification.",
        ))
    elif transcript_words:
        for text_path, text in _observation_texts(observation):
            hits = find_verbatim_overlap_hits(text, transcript_words, window_words=VERBATIM_WINDOW_WORDS)
            if hits:
                quotation_reasons.append(_reason(
                    E.ELIGIBILITY_VERBATIM_OVERLAP_OVER_THRESHOLD,
                    "Observation text matches a verbatim transcript window over threshold.",
                    field=text_path,
                    window_words=VERBATIM_WINDOW_WORDS,
                ))
    checks.append(_check("quotation_and_overlap", quotation_reasons))

    # 7. Attribution and source publication disclosure.
    attribution_reasons: list[dict[str, Any]] = []
    attribution = source.get("attribution") if isinstance(source.get("attribution"), Mapping) else {}
    if not _is_nonempty_str(attribution.get("required_text")) or not _is_nonempty_str(attribution.get("display_name")):
        attribution_reasons.append(_reason(
            E.ELIGIBILITY_ATTRIBUTION_MISSING,
            "Source attribution display name and required text are required.",
        ))
    publication_policy = source.get("publication") if isinstance(source.get("publication"), Mapping) else {}
    if not _is_nonempty_str(publication_policy.get("disclosure")):
        attribution_reasons.append(_reason(
            E.ELIGIBILITY_PUBLICATION_DISCLOSURE_MISSING,
            "Source publication disclosure template is required.",
        ))
    checks.append(_check("attribution_and_disclosure", attribution_reasons))

    # 8. Provenance and official source link.
    provenance_reasons: list[dict[str, Any]] = []
    official_url = observation.get("official_source_url")
    if not _is_nonempty_str(official_url):
        provenance_reasons.append(_reason(
            E.ELIGIBILITY_OFFICIAL_SOURCE_URL_MISSING,
            "Official source URL is required for publication.",
        ))
    else:
        parsed = urlparse(str(official_url).strip())
        hosts = _official_hosts(source)
        if parsed.scheme != "https" or not parsed.hostname or (hosts and parsed.hostname not in hosts):
            provenance_reasons.append(_reason(
                E.ELIGIBILITY_OFFICIAL_SOURCE_URL_INVALID,
                "Official source URL must be HTTPS on a declared official host.",
                official_source_url=official_url,
            ))
        elif isinstance(episode, Mapping):
            official_episode = canonical_episode_url(episode.get("episode_url"))
            official_value = canonical_episode_url(str(official_url))
            if official_episode and official_value != official_episode:
                provenance_reasons.append(_reason(
                    E.ELIGIBILITY_OFFICIAL_SOURCE_URL_MISMATCH,
                    "Official source URL does not match the official episode link.",
                    official_source_url=official_url,
                    episode_url=episode.get("episode_url"),
                ))
    if not isinstance(provenance, Mapping) or not provenance:
        provenance_reasons.append(_reason(E.ELIGIBILITY_PROVENANCE_INVALID, "Observation provenance is missing."))
    else:
        registry_revision = provenance.get("source_registry_revision")
        if not isinstance(registry_revision, int) or isinstance(registry_revision, bool) or registry_revision < 1:
            provenance_reasons.append(_reason(
                E.ELIGIBILITY_PROVENANCE_INVALID,
                "provenance.source_registry_revision must be a positive integer.",
            ))
        for field in ("source_record_sha256", "transcript_sha256", "proposal_sha256"):
            if not is_hex64(provenance.get(field)):
                provenance_reasons.append(_reason(
                    E.ELIGIBILITY_PROVENANCE_INVALID,
                    f"provenance.{field} must be 64 lowercase hex characters.",
                    field=field,
                ))
        if not _is_nonempty_str(provenance.get("normalization_engine_version")):
            provenance_reasons.append(_reason(
                E.ELIGIBILITY_PROVENANCE_INVALID,
                "provenance.normalization_engine_version is required.",
            ))
        if isinstance(episode, Mapping):
            episode_sha = episode.get("source_record_sha256")
            if is_hex64(episode_sha) and provenance.get("source_record_sha256") != episode_sha:
                provenance_reasons.append(_reason(
                    E.ELIGIBILITY_PROVENANCE_INVALID,
                    "Observation source_record_sha256 does not match the current episode revision.",
                ))
    checks.append(_check("provenance_and_official_link", provenance_reasons))

    # 9. Speaker attribution.
    speaker_reasons: list[dict[str, Any]] = []
    speaker = observation.get("speaker") if isinstance(observation.get("speaker"), Mapping) else {}
    if not _is_nonempty_str(speaker.get("display_name")) or speaker.get("role") not in SPEAKER_ROLES:
        speaker_reasons.append(_reason(
            E.ELIGIBILITY_SPEAKER_ATTRIBUTION_INVALID,
            "Speaker display name and role are required.",
        ))
    attribution_status = speaker.get("attribution_status")
    if attribution_status == "unconfirmed":
        speaker_reasons.append(_reason(
            E.ELIGIBILITY_SPEAKER_UNCONFIRMED,
            "Unconfirmed speaker attribution cannot be published.",
        ))
    elif attribution_status not in {"registry_match", "transcript_confirmed"}:
        speaker_reasons.append(_reason(
            E.ELIGIBILITY_SPEAKER_ATTRIBUTION_INVALID,
            "Speaker attribution_status is invalid.",
            attribution_status=attribution_status,
        ))
    checks.append(_check("speaker_attribution", speaker_reasons))

    # 10. AI-assisted disclosure.
    disclosure_reasons: list[dict[str, Any]] = []
    ai_assisted = observation.get("ai_assisted")
    disclosure = observation.get("ai_disclosure")
    if ai_assisted is True:
        if not _is_nonempty_str(disclosure):
            disclosure_reasons.append(_reason(
                E.ELIGIBILITY_AI_DISCLOSURE_MISSING,
                "ai_assisted true requires a non-empty ai_disclosure.",
            ))
        else:
            folded = str(disclosure).casefold()
            if "ai-assisted" not in folded and "ai assisted" not in folded:
                disclosure_reasons.append(_reason(
                    E.ELIGIBILITY_AI_DISCLOSURE_INVALID,
                    "AI-assisted disclosure must state that the record is AI-assisted.",
                ))
    elif not isinstance(ai_assisted, bool):
        disclosure_reasons.append(_reason(
            E.ELIGIBILITY_AI_DISCLOSURE_INVALID,
            "ai_assisted must be a boolean.",
        ))
    checks.append(_check("ai_disclosure", disclosure_reasons))

    # 11. Duplicate and conflict dispositions.
    duplicate_reasons: list[dict[str, Any]] = []
    duplicate_signal = bool(signals.get("duplicate_signal"))
    conflict_signal = bool(signals.get("conflict_signal"))
    duplicate_disposition = decision_dict.get("duplicate_disposition") if decision_dict else None
    conflict_disposition = decision_dict.get("conflict_disposition") if decision_dict else None
    if duplicate_signal:
        if duplicate_disposition is None:
            duplicate_reasons.append(_reason(
                E.ELIGIBILITY_DUPLICATE_DISPOSITION_MISSING,
                "Duplicate candidate requires a recorded duplicate disposition.",
            ))
        elif duplicate_disposition not in ALLOWED_DUPLICATE_FOR_ELIGIBILITY:
            duplicate_reasons.append(_reason(
                E.ELIGIBILITY_DUPLICATE_UNRESOLVED,
                "Recorded duplicate disposition does not permit publication.",
                duplicate_disposition=duplicate_disposition,
            ))
    elif duplicate_disposition in {"rejected_duplicate", "withheld"}:
        duplicate_reasons.append(_reason(
            E.ELIGIBILITY_DUPLICATE_UNRESOLVED,
            "Recorded duplicate disposition blocks publication.",
            duplicate_disposition=duplicate_disposition,
        ))
    if conflict_signal:
        if conflict_disposition is None:
            duplicate_reasons.append(_reason(
                E.ELIGIBILITY_CONFLICT_DISPOSITION_MISSING,
                "Conflicting interpretation overlap requires a recorded conflict disposition.",
            ))
        elif conflict_disposition not in ALLOWED_CONFLICT_FOR_ELIGIBILITY:
            duplicate_reasons.append(_reason(
                E.ELIGIBILITY_CONFLICT_UNRESOLVED,
                "Recorded conflict disposition does not permit publication.",
                conflict_disposition=conflict_disposition,
            ))
    elif conflict_disposition in {"withheld"}:
        duplicate_reasons.append(_reason(
            E.ELIGIBILITY_CONFLICT_UNRESOLVED,
            "Recorded conflict disposition blocks publication.",
            conflict_disposition=conflict_disposition,
        ))
    checks.append(_check("duplicate_and_conflict_dispositions", duplicate_reasons))

    # 12. Source publication policy and channel.
    chosen_channel, policy_reasons = _choose_channel(source, channel)
    checks.append(_check("source_publication_policy", policy_reasons))

    blocking_reasons: list[dict[str, Any]] = []
    for check in checks:
        blocking_reasons.extend(check["reasons"])
    reason_codes = sorted({str(item["code"]) for item in blocking_reasons})
    return {
        "schema_version": "1.0",
        "engine_version": ELIGIBILITY_ENGINE_VERSION,
        "observation_id": observation.get("observation_id"),
        "source_id": observation.get("source_id"),
        "episode_id": observation.get("episode_id"),
        "revision": observation.get("revision"),
        "content_sha256": observation_content_sha256(observation),
        "provenance_sha256": observation_provenance_sha256(observation),
        "decision_id": decision_dict.get("decision_id") if decision_dict else None,
        "decision": decision_dict.get("decision") if decision_dict else None,
        "eligible": not blocking_reasons,
        "blocked": bool(blocking_reasons),
        "channel": chosen_channel,
        "checks": checks,
        "blocking_reasons": blocking_reasons,
        "reason_codes": reason_codes,
        "automated_grounding_status": grounding_status,
        "rights_status": {
            dimension: dict(rights_map.get(dimension) or {}).get("status", "unknown")
            for dimension in ("acquisition", "processing", "quotation", "publication")
        },
        "duplicate_signal": duplicate_signal,
        "conflict_signal": conflict_signal,
        "human_editorial_approval_required": True,
        "automated_signals_only_establish_truth": False,
    }


def _transcript_words(document: Mapping[str, Any] | None) -> list[str] | None:
    if not isinstance(document, Mapping):
        return None
    text = document.get("normalized_text")
    if not isinstance(text, str):
        return None
    return [match.group(0).lower() for match in WORD_RE.finditer(text)]


class EligibilityService:
    """Publication eligibility service over stored PRI6 review/rights state."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
        workspace: ResearchWorkspace | None = None,
        store: ReviewStore | None = None,
        review: EditorialReviewService | None = None,
        rights: RightsService | None = None,
    ) -> None:
        self.workspace = workspace or ResearchWorkspace(
            root=root,
            state_dir=state_dir,
            registry_path=registry_path,
            clock=clock,
        )
        self.root = self.workspace.root
        self.state_root = self.workspace.state_root
        self.clock = clock
        self.store = store or ReviewStore(self.state_root, clock=clock)
        self.review = review or EditorialReviewService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
        )
        self.rights = rights or RightsService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
        )

    def check_observation(
        self,
        observation_id: str,
        *,
        revision: int | None = None,
        channel: str | None = None,
    ) -> dict[str, Any]:
        self.review.sync_observations()
        latest = self.store.latest_revision(observation_id)
        if latest is None:
            raise EligibilityError(
                E.REVIEW_OBSERVATION_UNKNOWN,
                "Unknown observation_id.",
                observation_id=observation_id,
            )
        selected = latest if revision is None else self.store.get_revision(observation_id, revision)
        if selected is None:
            raise EligibilityError(
                E.REVIEW_REVISION_UNKNOWN,
                "Requested observation revision does not exist.",
                observation_id=observation_id,
                revision=revision,
            )
        observation = selected["observation"]
        source_id = str(observation.get("source_id"))
        episode_id = str(observation.get("episode_id"))
        record = self.review._record_for(observation_id)
        source = (record or {}).get("source") or self.workspace.source_record(source_id) or {}
        episode = (record or {}).get("episode") or self.workspace.episode_record(source_id, episode_id)
        structural_errors: list[dict[str, Any]] = []
        if source and episode:
            structural_errors = validate_observation(
                observation,
                source=source,
                episode=episode,
                path="observation",
                base_dir=self.root,
            )
        else:
            structural_errors = [{
                "code": E.OBSERVATION_SOURCE_UNKNOWN,
                "path": "observation",
                "message": "Source or episode context is missing.",
            }]
        decision = self.store.latest_decision(observation_id)
        grounding = self.review._grounding_for(record, observation)
        rights = self.rights.effective_rights(source_id, episode_id=episode_id)
        signals = self.review._duplicate_signals(source_id, episode_id, observation_id)
        transcript_words = _transcript_words(record.get("document") if record else None)
        result = evaluate_observation_eligibility(
            observation,
            source=source,
            episode=episode,
            decision=decision,
            grounding=grounding,
            rights=rights,
            duplicate_signals=signals,
            channel=channel,
            transcript_words=transcript_words,
            transcript_available=transcript_words is not None,
            structural_errors=structural_errors,
        )
        result["revision"] = selected["revision"]
        result["content_sha256"] = selected["content_sha256"]
        result["provenance_sha256"] = selected["provenance_sha256"]
        return result

    def check_batch(
        self,
        observation_ids: list[str],
        *,
        channel: str | None = None,
    ) -> dict[str, Any]:
        results = [
            self.check_observation(observation_id, channel=channel)
            for observation_id in observation_ids
        ]
        return {
            "schema_version": "1.0",
            "engine_version": ELIGIBILITY_ENGINE_VERSION,
            "channel": channel,
            "count": len(results),
            "eligible_count": sum(1 for item in results if item.get("eligible")),
            "blocked_count": sum(1 for item in results if not item.get("eligible")),
            "results": results,
        }


__all__ = [
    "ELIGIBILITY_ENGINE_VERSION",
    "EligibilityError",
    "EligibilityService",
    "VERBATIM_WINDOW_WORDS",
    "evaluate_observation_eligibility",
]
