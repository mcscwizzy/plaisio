"""Reusable PRI6 backend facade for the future PLAISIO Research Console.

Presentation layers (CLI in PRI6, local console UI in PRI7) call these business
rule services directly. No presentation or HTTP concerns live here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .eligibility import EligibilityService
from .publication import PublicationService
from .review import EditorialReviewService
from .review_store import ReviewStore
from .rights import RightsService
from .workspace import ROOT, ResearchWorkspace

BACKEND_VERSION = "pri6-backend/1.0"


class ResearchBackend:
    """Single composition root for PRI6 review, rights, and publication services."""

    def __init__(
        self,
        *,
        root: Path | str = ROOT,
        state_dir: Path | str | None = None,
        registry_path: Path | str | None = None,
        clock: Any = None,
    ) -> None:
        self.workspace = ResearchWorkspace(
            root=root,
            state_dir=state_dir,
            registry_path=registry_path,
            clock=clock,
        )
        self.root = self.workspace.root
        self.state_root = self.workspace.state_root
        self.clock = clock
        self.store = ReviewStore(self.state_root, clock=clock)
        self.review = EditorialReviewService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
        )
        self.rights = RightsService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
        )
        self.eligibility = EligibilityService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
            review=self.review,
            rights=self.rights,
        )
        self.publication = PublicationService(
            root=self.root,
            state_dir=self.state_root,
            registry_path=registry_path,
            clock=clock,
            workspace=self.workspace,
            store=self.store,
            review=self.review,
            rights=self.rights,
            eligibility=self.eligibility,
        )

    # Review workflows
    def sync_observations(self, **kwargs: Any) -> dict[str, Any]:
        return self.review.sync_observations(**kwargs)

    def review_queue(self, **kwargs: Any) -> dict[str, Any]:
        return self.review.review_queue(**kwargs)

    def pending_review_queue(self, **kwargs: Any) -> dict[str, Any]:
        return self.review.pending_review_queue(**kwargs)

    def inspect_observation(self, observation_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.review.inspect_observation(observation_id, **kwargs)

    def edit_observation(self, observation_id: str, changes: Any, **kwargs: Any) -> dict[str, Any]:
        return self.review.edit_observation(observation_id, changes, **kwargs)

    def compare_revisions(self, observation_id: str, from_revision: int, to_revision: int) -> dict[str, Any]:
        return self.review.compare_revisions(observation_id, from_revision, to_revision)

    def record_decision(self, observation_id: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.review.record_decision(observation_id, *args, **kwargs)

    def batch_approve(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.review.batch_approve(*args, **kwargs)

    def audit_export(self, **kwargs: Any) -> dict[str, Any]:
        return self.review.audit_export(**kwargs)

    def quality_report(self, **kwargs: Any) -> dict[str, Any]:
        return self.review.quality_report(**kwargs)

    # Rights workflows
    def record_rights_decision(self, **kwargs: Any) -> dict[str, Any]:
        return self.rights.record_decision(**kwargs)

    def revoke_rights_decision(self, **kwargs: Any) -> dict[str, Any]:
        return self.rights.revoke_decision(**kwargs)

    def rights_summary(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.rights.rights_summary(source_id, **kwargs)

    def current_rights(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.rights.effective_rights(source_id, **kwargs)

    # Eligibility checks
    def check_eligibility(self, observation_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.eligibility.check_observation(observation_id, **kwargs)

    def check_eligibility_batch(self, observation_ids: list[str], **kwargs: Any) -> dict[str, Any]:
        return self.eligibility.check_batch(observation_ids, **kwargs)

    # Publication workflows
    def preview_publication(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.publication.preview_publication(source_id, **kwargs)

    def generate_publication(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.publication.generate_publication(source_id, **kwargs)

    def verify_publication(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.publication.verify_publication(source_id, **kwargs)

    def rollback_publication(self, source_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.publication.rollback_publication(source_id, **kwargs)


__all__ = ["BACKEND_VERSION", "ResearchBackend"]
