"""PRI5 research classification validation.

Only shared subject IDs from ``bhf_web.services.research_subjects`` and allowed
evidence classifications are accepted. Unknown or invented classifications are
reported as errors; no fallback subject is guessed.
"""

from __future__ import annotations

from typing import Any, Mapping

from bhf_web.services.research_subjects import SUBJECT_LABELS

from . import errors as E

ALLOWED_EVIDENCE_CLASSIFICATIONS = frozenset({
    "secondary_source_interpretation",
    "secondary_source_report_of_evidence",
    "textual_observation",
    "historical_context",
    "literary_observation",
    "language_observation",
    "theological_interpretation",
    "other",
})
ALLOWED_ORIGINAL_LANGUAGES = frozenset({"hebrew", "aramaic", "greek", "other"})


def _error(code: str, path: str, message: str, **details: Any) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "path": path, "message": message}
    if details:
        error["details"] = details
    return error


def validate_classification_fields(observation: Mapping[str, Any], *, path: str = "") -> list[dict[str, Any]]:
    """Validate shared subjects, evidence classifications, and language fields."""

    errors: list[dict[str, Any]] = []
    prefix = f"{path}." if path else ""
    subjects = observation.get("research_subjects")
    if not isinstance(subjects, list) or not subjects:
        errors.append(_error(E.OBSERVATION_SUBJECT_UNKNOWN, f"{prefix}research_subjects", "At least one shared research subject is required."))
    else:
        seen: set[str] = set()
        for index, subject in enumerate(subjects):
            subject_path = f"{prefix}research_subjects[{index}]"
            if not isinstance(subject, str) or subject not in SUBJECT_LABELS:
                errors.append(_error(E.OBSERVATION_SUBJECT_UNKNOWN, subject_path, "Unknown research subject; do not invent or guess a subject.", value=subject))
            elif subject in seen:
                errors.append(_error(E.FIELD_VALUE_INVALID, subject_path, "Duplicate research subject.", value=subject))
            else:
                seen.add(subject)
    classifications = observation.get("evidence_classifications")
    if not isinstance(classifications, list) or not classifications:
        errors.append(_error(E.OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID, f"{prefix}evidence_classifications", "At least one allowed evidence classification is required."))
    else:
        seen_classifications: set[str] = set()
        for index, classification in enumerate(classifications):
            class_path = f"{prefix}evidence_classifications[{index}]"
            if not isinstance(classification, str) or classification not in ALLOWED_EVIDENCE_CLASSIFICATIONS:
                errors.append(_error(E.OBSERVATION_EVIDENCE_CLASSIFICATION_INVALID, class_path, "Unknown evidence classification.", value=classification))
            elif classification in seen_classifications:
                errors.append(_error(E.FIELD_VALUE_INVALID, class_path, "Duplicate evidence classification.", value=classification))
            else:
                seen_classifications.add(classification)
    historical = observation.get("historical_cultural_context")
    if historical is not None and not isinstance(historical, str):
        errors.append(_error(E.FIELD_TYPE_INVALID, f"{prefix}historical_cultural_context", "historical_cultural_context must be a string or null."))
    language_observations = observation.get("original_language_observations")
    if language_observations is not None:
        if not isinstance(language_observations, list):
            errors.append(_error(E.FIELD_TYPE_INVALID, f"{prefix}original_language_observations", "original_language_observations must be an array."))
        else:
            for index, item in enumerate(language_observations):
                item_path = f"{prefix}original_language_observations[{index}]"
                if not isinstance(item, Mapping):
                    errors.append(_error(E.FIELD_TYPE_INVALID, item_path, "Language observation must be an object."))
                    continue
                language = item.get("language")
                if language not in ALLOWED_ORIGINAL_LANGUAGES:
                    errors.append(_error(E.FIELD_VALUE_INVALID, f"{item_path}.language", "Unknown original language.", value=language))
                if not isinstance(item.get("observation"), str) or not item.get("observation", "").strip():
                    errors.append(_error(E.FIELD_VALUE_INVALID, f"{item_path}.observation", "Language observation text is required."))
    competing = observation.get("competing_interpretations")
    if competing is not None:
        if not isinstance(competing, list):
            errors.append(_error(E.FIELD_TYPE_INVALID, f"{prefix}competing_interpretations", "competing_interpretations must be an array."))
        else:
            for index, item in enumerate(competing):
                item_path = f"{prefix}competing_interpretations[{index}]"
                if not isinstance(item, Mapping):
                    errors.append(_error(E.FIELD_TYPE_INVALID, item_path, "Competing interpretation must be an object."))
                    continue
                if not isinstance(item.get("position"), str) or not item.get("position", "").strip():
                    errors.append(_error(E.FIELD_VALUE_INVALID, f"{item_path}.position", "Competing interpretation position is required."))
                for optional in ("advocate_or_tradition", "speaker_assessment"):
                    if item.get(optional) is not None and not isinstance(item.get(optional), str):
                        errors.append(_error(E.FIELD_TYPE_INVALID, f"{item_path}.{optional}", f"{optional} must be a string or null."))
    return errors


def classification_report(observation: Mapping[str, Any]) -> dict[str, Any]:
    errors = validate_classification_fields(observation)
    subjects = observation.get("research_subjects") if isinstance(observation.get("research_subjects"), list) else []
    classifications = observation.get("evidence_classifications") if isinstance(observation.get("evidence_classifications"), list) else []
    language_observations = observation.get("original_language_observations") if isinstance(observation.get("original_language_observations"), list) else []
    competing = observation.get("competing_interpretations") if isinstance(observation.get("competing_interpretations"), list) else []
    return {
        "schema_version": "1.0",
        "valid": not errors,
        "errors": errors,
        "research_subjects": subjects,
        "evidence_classifications": classifications,
        "language_observation_count": len(language_observations),
        "competing_interpretation_count": len(competing),
        "historical_cultural_context_present": bool(observation.get("historical_cultural_context")),
        "independent_qualifications_present": bool(observation.get("interpretive_qualifications")),
        "human_review_granted": False,
    }


__all__ = [
    "ALLOWED_EVIDENCE_CLASSIFICATIONS",
    "ALLOWED_ORIGINAL_LANGUAGES",
    "classification_report",
    "validate_classification_fields",
]
