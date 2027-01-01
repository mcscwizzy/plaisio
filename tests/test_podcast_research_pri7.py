"""PRI7 tests for the private, local-only PLAISIO Research Console.

All tests run against isolated temporary private state built from synthetic
fixtures. They do not ingest real podcast transcripts, publish real research,
touch CKL scholarship, or expose the console publicly.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import tools.research_console.app as console_app_module
from tools.research_console.app import create_app
from tools.research_console.backups import BackupService
from tools.research_console.config import (
    ConsoleConfig,
    ConsoleConfigError,
    DEFAULT_HOST,
    DEFAULT_PORT,
    validate_bind_host,
    validate_port,
)
from tools.research_console.demo import build_demo_workspace
from tools.research_console.security import ConsoleSecurityError, reject_credential_fields
from tools.research_console.service import ConsoleActionError, ConsoleService
from framework.research.podcasts import FakeWorkerAdapter, PublicationError, QueueError, ResearchBackend
from framework.research.podcasts import errors as E
from framework.research.podcasts.storage import safe_join
from framework.research.podcasts.validators import load_source_episodes, validate_registry

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://testserver"
OPERATOR_TOKEN = "operator-test-token"
REVIEWER_TOKEN = "reviewer-test-token"


class Clock:
    def __init__(self) -> None:
        self.value = datetime(2026, 3, 1, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.value

    def advance(self, **kwargs: Any) -> None:
        self.value += timedelta(**kwargs)


def make_config(tmp_path: Path, *, clock: Any = None, demo: bool = True, **kwargs: Any) -> ConsoleConfig:
    config = ConsoleConfig.build(
        root=ROOT,
        state_dir=tmp_path / "state",
        operator_token=OPERATOR_TOKEN,
        reviewer_token=REVIEWER_TOKEN,
        clock=clock,
        demo=demo,
        **kwargs,
    )
    if demo:
        build_demo_workspace(config, rebuild=True)
    return config


def csrf_from(html: str) -> str:
    import re

    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "CSRF token not found in rendered page"
    return match.group(1)


def login(client: TestClient, token: str) -> TestClient:
    response = client.post(
        "/login",
        data={"token": token, "next": "/"},
        headers={"Origin": ORIGIN},
        follow_redirects=True,
    )
    assert response.status_code == 200, response.text[:500]
    return client


def post(client: TestClient, url: str, data: dict[str, Any] | None = None, *, csrf: str | None = None, headers: dict[str, str] | None = None, follow_redirects: bool = True):
    payload = dict(data or {})
    if csrf is None:
        page = client.get("/settings")
        csrf = csrf_from(page.text)
    payload.setdefault("csrf_token", csrf)
    merged_headers = {"Origin": ORIGIN}
    if headers:
        merged_headers.update(headers)
    return client.post(url, data=payload, headers=merged_headers, follow_redirects=follow_redirects)


def error_code_from(html: str) -> str:
    import re

    match = re.search(r'data-testid="error-code">([^<]+)<', html)
    return match.group(1).strip() if match else ""


def assignment_episode_ids(assignment: dict[str, Any]) -> list[str]:
    return [str(entry.get("episode_id")) for entry in assignment.get("assigned_episodes") or []]


def worker_assignment(config: ConsoleConfig, service: ConsoleService, job_id: str) -> dict[str, Any]:
    selected = service.worker_view(job_id=job_id)["selected"]
    session = selected["selected_session"]
    assert session is not None
    assignment_path = safe_join(config.state_dir, *str(session["assignment_relpath"]).split("/"))
    return json.loads(assignment_path.read_text(encoding="utf-8"))


def enqueue_fake_job(
    service: ConsoleService,
    *,
    episode_ids: list[str],
    source_id: str = "pri5-workshop",
    batch_size: int = 1,
    max_attempts: int = 2,
) -> str:
    result = service.enqueue_from_form(
        source_id=source_id,
        episode_ids=episode_ids,
        adapter="fake",
        template_id="research-extraction-pri5",
        batch_size=str(batch_size),
        budget_minutes="45",
        max_attempts=str(max_attempts),
        priority="0",
        actor="local-operator",
        role="operator",
    )
    return str(result["job_id"])


def complete_fake_job(config: ConsoleConfig, service: ConsoleService, job_id: str, *, behavior: dict[str, Any] | None = None) -> dict[str, Any]:
    import re

    service.generate_prompt(job_id, budget_minutes=45, new_session=False, confirm=False, actor="local-operator", role="operator")
    assignment = worker_assignment(config, service, job_id)
    emitted = FakeWorkerAdapter(behavior=behavior).run_session(assignment, state_root=config.state_dir)
    result = service.ingest_job(job_id, actor="local-operator", role="operator")
    return {"assignment": assignment, "emitted": emitted, "ingest": result}


def sync_and_find_observation(service: ConsoleService, episode_id: str) -> dict[str, Any]:
    backend = service.backend()
    backend.sync_observations()
    items = backend.review_queue()["items"]
    return next(item for item in items if item["episode_id"] == episode_id)


def approve_observation(service: ConsoleService, observation_id: str, *, reviewer_id: str = "Reviewer One") -> dict[str, Any]:
    inspection = service.backend().inspect_observation(observation_id)
    form: dict[str, Any] = {
        "reviewer_id": reviewer_id,
        "decision": "approved",
        "confirm": "yes",
        "notes": "Synthetic human review approval for PRI7 verification.",
    }
    if inspection["grounding"]["automated_grounding_status"] not in {"confirmed", "not_applicable"}:
        form["grounding_disposition"] = "accepted_with_limitations"
    signals = inspection["duplicate_signals"]
    if signals.get("duplicate_signal"):
        form["duplicate_disposition"] = "retained_distinct"
    if signals.get("conflict_signal"):
        form["conflict_disposition"] = "qualified"
    return service.review_decision_from_form(observation_id, form, actor=reviewer_id, role="reviewer")


def grant_all_rights(service: ConsoleService, source_id: str = "pri5-workshop", *, episode_id: str = "") -> None:
    for dimension in ("acquisition", "processing", "quotation", "publication"):
        service.record_rights_from_form(
            source_id,
            episode_id=episode_id,
            form={
                "dimension": dimension,
                "status": "granted",
                "scope": "Synthetic PRI7 verification scope",
                "evidence_ref": f"synthetic-evidence-{dimension}",
                "decided_at": "2026-01-15",
                "reviewer_id": "Reviewer One",
                "confirm": "yes",
                "notes": f"Synthetic {dimension} grant for isolated console tests.",
            },
            actor="Reviewer One",
            role="reviewer",
        )


def prepare_publishable_workspace(tmp_path: Path) -> tuple[ConsoleConfig, ConsoleService, str, str]:
    config = make_config(tmp_path)
    service = ConsoleService(config)
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
    complete_fake_job(config, service, job_id)
    observation = sync_and_find_observation(service, "pri5-workshop:ep-explicit")
    observation_id = str(observation["observation_id"])
    approve_observation(service, observation_id)
    grant_all_rights(service)
    return config, service, job_id, observation_id


# ---------------------------------------------------------------------------
# Workspace, bind, and isolation


def test_demo_workspace_is_isolated_marked_and_has_all_queue_states(tmp_path):
    tracked_before = (ROOT / "framework/research/podcasts/sources.json").read_bytes()
    config = make_config(tmp_path)
    service = ConsoleService(config)
    overview = service.overview()
    assert config.is_demo_workspace is True
    assert config.demo_marker_path.is_file()
    marker = json.loads(config.demo_marker_path.read_text(encoding="utf-8"))
    assert marker["synthetic_demo"] is True
    assert config.registry_path.resolve() != config.tracked_registry_path.resolve()
    assert config.tracked_registry_path.resolve().is_relative_to(tmp_path.resolve()) is False
    assert (ROOT / "framework/research/podcasts/sources.json").read_bytes() == tracked_before
    assert overview["source_count"] == 3
    assert overview["registry_episode_count"] == 10
    assert overview["job_count"] == 10
    assert set(overview["job_status_counts"]) == {
        "pending", "running", "paused", "retry_wait", "completed", "failed", "cancelled", "review_required"
    }
    assert overview["job_status_counts"] == {
        "pending": 1, "running": 2, "paused": 1, "retry_wait": 1,
        "completed": 2, "failed": 1, "cancelled": 1, "review_required": 1,
    }
    assert overview["active_session_count"] == 2
    assert overview["review"]["observation_count"] == 3
    assert overview["is_demo"] is True
    quality = service.quality_view()
    assert quality["duplicate_candidate_group_count"] >= 1
    assert quality["conflict_group_count"] == 1
    assert quality["source_filter"] == ""
    assert service.settings_view()["is_demo"] is True
    assert "Synthetic demo workspace" in console_app_module.env.get_template("base.html").render(
        config=config, session=None, demo_marker=config.demo_marker(), is_demo=True,
        nav_items=console_app_module.NAV_ITEMS, active_page="login", notice_text="",
        error_detail=None, csrf_token="", role_label="", permissions=[], can=lambda _p: False,
        current_path="/login",
    )


def test_bind_loopback_defaults_and_configuration_validation(tmp_path):
    assert DEFAULT_HOST == "127.0.0.1"
    assert DEFAULT_PORT == 8790
    assert validate_bind_host("127.0.0.1") == "127.0.0.1"
    assert validate_bind_host("localhost") == "localhost"
    with pytest.raises(ConsoleConfigError) as excinfo:
        validate_bind_host("0.0.0.0")
    assert excinfo.value.code == "CONSOLE_NON_LOOPBACK_BIND_FORBIDDEN"
    assert validate_bind_host("0.0.0.0", allow_non_loopback=True) == "0.0.0.0"
    with pytest.raises(ConsoleConfigError):
        validate_port(0)
    with pytest.raises(ConsoleConfigError):
        validate_port(70000)
    config = make_config(tmp_path, demo=False)
    assert config.host == "127.0.0.1"
    assert config.port == 8790
    assert config.state_dir.is_relative_to(tmp_path)
    with pytest.raises(ConsoleConfigError) as demo_exc:
        bad = ConsoleConfig.build(
            root=ROOT,
            state_dir=tmp_path / "bad-demo",
            registry_path=ROOT / "framework/research/podcasts/sources.json",
            operator_token=OPERATOR_TOKEN,
            reviewer_token=REVIEWER_TOKEN,
        )
        build_demo_workspace(bad, rebuild=True)
    assert demo_exc.value.code == "DEMO_REGISTRY_PATH_UNSAFE"


def test_state_and_runtime_are_excluded_from_public_packaging(tmp_path):
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    vercelignore = (ROOT / ".vercelignore").read_text(encoding="utf-8")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "tools/research_console" not in pyproject
    assert "tools/**" in vercelignore
    assert "docs/**" in vercelignore
    assert "tests/**" in vercelignore
    assert ".bhf-data/*" in gitignore
    public_roots = [ROOT / "bhf_web", ROOT / "bhf_agent", ROOT / "framework"]
    for module_root in public_roots:
        for path in module_root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "tools.research_console" not in text, f"public runtime imports console: {path}"
            assert "research_console" not in text, f"public runtime references console: {path}"
    for path in (ROOT / "tools/research_console").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "from bhf_web" not in text
        assert "import bhf_web" not in text
        assert "from bhf_agent" not in text


# ---------------------------------------------------------------------------
# Authentication, CSRF, origin, permissions, sessions


def test_auth_session_csrf_origin_permissions_and_logout(tmp_path):
    config = make_config(tmp_path)
    app = create_app(config)
    with TestClient(app, follow_redirects=False) as anon:
        assert anon.get("/").status_code == 303
        assert anon.get("/").headers["location"].startswith("/login")
        bad = anon.post("/login", data={"token": "wrong", "next": "/"}, headers={"Origin": ORIGIN})
        assert bad.status_code == 401
        assert "Invalid local console token" in bad.text
        # Login without Origin/Referer is refused.
        no_origin = anon.post("/login", data={"token": OPERATOR_TOKEN, "next": "/"})
        assert no_origin.status_code == 403
        no_session = anon.post("/queue/recover", data={"csrf_token": "x"}, headers={"Origin": ORIGIN})
        assert no_session.status_code == 401
        assert error_code_from(no_session.text) == "SESSION_REQUIRED"

    with TestClient(app, follow_redirects=False) as operator:
        login_response = operator.post("/login", data={"token": OPERATOR_TOKEN, "next": "/"}, headers={"Origin": ORIGIN})
        assert login_response.status_code == 303
        cookie_header = login_response.headers.get("set-cookie", "")
        assert "HttpOnly" in cookie_header
        assert "SameSite=strict" in cookie_header or "samesite=strict" in cookie_header.lower()
        page = operator.get("/")
        csrf = csrf_from(page.text)
        # Cross-origin POST is refused.
        cross = operator.post("/queue/recover", data={"csrf_token": csrf}, headers={"Origin": "http://evil.test"})
        assert cross.status_code == 403
        # Missing CSRF is refused.
        missing = operator.post("/queue/recover", data={}, headers={"Origin": ORIGIN})
        assert missing.status_code == 403
        # Permission separation: operator cannot perform reviewer actions.
        forbidden = operator.post(
            "/rights/pri5-workshop/decide",
            data={"csrf_token": csrf, "dimension": "publication", "status": "granted", "scope": "x", "evidence_ref": "ev", "decided_at": "2026-01-15", "reviewer_id": "Reviewer One", "confirm": "yes"},
            headers={"Origin": ORIGIN},
        )
        assert forbidden.status_code == 403
        assert error_code_from(forbidden.text) == "PERMISSION_DENIED"
        # Operator logout requires CSRF and clears cookie; next GET redirects.
        logout = operator.post("/logout", data={"csrf_token": csrf}, headers={"Origin": ORIGIN})
        assert logout.status_code == 303
        assert "/login" in logout.headers["location"]
        assert operator.get("/").status_code == 303

    with TestClient(app, follow_redirects=False) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        reviewer_csrf = csrf_from(reviewer.get("/").text)
        assert reviewer.get("/queue").status_code == 200
        assert reviewer.get("/queue").text.find('action="/queue/recover"') == -1
        assert "Read-only session" in reviewer.get("/worker").text
        # Permission separation: reviewer cannot perform worker actions.
        blocked = reviewer.post("/queue/recover", data={"csrf_token": reviewer_csrf}, headers={"Origin": ORIGIN})
        assert blocked.status_code == 403
        assert error_code_from(blocked.text) == "PERMISSION_DENIED"
        # Reviewer can see review controls.
        assert reviewer.get("/review").text.find('data-testid="observation-card"') != -1
        assert "sign in with the operator token" in reviewer.get("/settings").text


def test_all_primary_pages_render_with_real_data_and_demo_banner(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        expected = {
            "/": "Dashboard",
            "/registry": "Podcast Registry",
            "/episodes": "Episodes",
            "/queue": "Job Queue",
            "/worker": "Worker Manager",
            "/review": "Editorial Review",
            "/quality": "Research Quality",
            "/rights": "Rights Management",
            "/publication": "Publication",
            "/prompts": "Prompt Manager",
            "/settings": "Settings",
        }
        for path, heading in expected.items():
            response = client.get(path)
            assert response.status_code == 200, path
            assert heading in response.text
            assert 'data-testid="demo-banner"' in response.text
            assert "Isolated synthetic demonstration workspace" in response.text
            assert "placeholder control" not in response.text.lower()
            assert "lorem ipsum" not in response.text.lower()
        # Selected job and observation inspection pages also render.
        worker_page = client.get("/worker?job_id=job-000003")
        assert worker_page.status_code == 200
        assert 'id="prompt-text"' in worker_page.text
        assert 'data-copy-target="prompt-text"' in worker_page.text
        assert "data-confirm-submit" in worker_page.text


# ---------------------------------------------------------------------------
# Complete synthetic ingestion workflow and continuation/recovery


def test_console_ingestion_prompt_copy_ingest_idempotency_and_audit(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get("/episodes").text)
        # Enqueue through the Episodes page/HTTP route.
        response = post(
            client,
            "/queue/enqueue",
            {
                "source_id": "pri5-workshop",
                "episode_ids": ["pri5-workshop:ep-explicit"],
                "adapter": "fake",
                "template_id": "research-extraction-pri5",
                "batch_size": "1",
                "budget_minutes": "45",
                "max_attempts": "2",
                "priority": "0",
            },
            csrf=csrf,
        )
        assert response.status_code == 200
        assert "Research batch created" in response.text
        job_id = "job-000011"
        assert job_id in str(response.url)
        worker_page = client.get(f"/worker?job_id={job_id}")
        assert "Generate prompt" in worker_page.text
        csrf = csrf_from(worker_page.text)
        prompt_response = post(client, f"/worker/{job_id}/prompt", {"budget_minutes": "45"}, csrf=csrf)
        assert prompt_response.status_code == 200
        assert "Worker prompt generated" in prompt_response.text
        assert 'id="prompt-text"' in prompt_response.text
        assert "<untrusted_podcast_metadata>" in prompt_response.text or "untrusted" in prompt_response.text.lower()
        assert "Copy Prompt" in prompt_response.text

        assignment = worker_assignment(config, service, job_id)
        assert assignment_episode_ids(assignment) == ["pri5-workshop:ep-explicit"]
        emitted = FakeWorkerAdapter().run_session(assignment, state_root=config.state_dir)
        assert emitted["emitted_count"] == 1
        worker_page = client.get(f"/worker?job_id={job_id}")
        assert emitted["emitted"][0]["file_name"] in worker_page.text
        csrf = csrf_from(worker_page.text)
        ingest_response = post(client, f"/worker/{job_id}/ingest", {}, csrf=csrf)
        assert ingest_response.status_code == 200
        assert "accepted=1" in str(ingest_response.url)
        assert "Accepted: 1" in ingest_response.text
        assert service.queue_service().queue.get_job(job_id)["status"] == "completed"
        # Second ingest is idempotent: no new accepted checkpoint/observation.
        first_proposals = service.queue_service().queue.proposal_count(job_id)
        second = service.ingest_job(job_id, actor="local-operator", role="operator")
        assert second["accepted_count"] == 0
        assert service.queue_service().queue.proposal_count(job_id) == first_proposals
        # Observation sync keeps human review pending; automated ingestion never approves.
        observation = sync_and_find_observation(service, "pri5-workshop:ep-explicit")
        assert observation["review_state"] == "pending"
        assert observation["current_decision"] is None
        actions = service.console_store().list_actions()
        action_names = [item["action"] for item in actions]
        assert "job_enqueued" in action_names
        assert "worker_prompt_generated" in action_names
        assert "worker_proposals_ingested" in action_names
        # Rendered quality/review pages reflect the new synthetic observation.
        review_page = client.get("/review?observation_id=" + quote(observation["observation_id"], safe=""))
        assert review_page.status_code == 200
        assert observation["observation_id"] in review_page.text


def test_worker_continuation_after_interruption_remaining_work_and_budget(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit", "pri5-workshop:ep-unanchored"], batch_size=2)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        worker_page = client.get(f"/worker?job_id={job_id}")
        assert "2" in worker_page.text
        csrf = csrf_from(worker_page.text)
        first_prompt = post(client, f"/worker/{job_id}/prompt", {"budget_minutes": "45"}, csrf=csrf)
        assert first_prompt.status_code == 200
        assignment = worker_assignment(config, service, job_id)
        assert len(assignment_episode_ids(assignment)) == 2
        assert assignment["budget_minutes"] == 45
        # Simulate an interrupted operator-attended run: one complete proposal plus a partial temp file.
        emitted = FakeWorkerAdapter(behavior={"interrupt_after": 1, "leave_partial": True}).run_session(assignment, state_root=config.state_dir)
        assert emitted["interrupted"] is True
        assert emitted["emitted_count"] == 1
        assert emitted["partial_file_relpath"]
        partial_path = safe_join(config.state_dir, *str(emitted["partial_file_relpath"]).split("/"))
        assert partial_path.is_file()
        worker_page = client.get(f"/worker?job_id={job_id}")
        assert emitted["emitted"][0]["file_name"] in worker_page.text
        assert ".json.tmp" in worker_page.text
        csrf = csrf_from(worker_page.text)
        ingest_response = post(client, f"/worker/{job_id}/ingest", {}, csrf=csrf)
        assert ingest_response.status_code == 200
        assert "Accepted: 1" in ingest_response.text
        assert service.queue_service().queue.get_job(job_id)["status"] == "running"
        selected = service.worker_view(job_id=job_id)["selected"]
        assert selected["remaining_count"] == 1
        assert selected["completed_count"] == 1
        # Continuation prompt needs confirmation and only assigns remaining episodes.
        no_confirm = post(client, f"/worker/{job_id}/prompt", {"budget_minutes": "45", "new_session": "yes"}, csrf=csrf, follow_redirects=False)
        assert no_confirm.status_code == 400
        assert error_code_from(no_confirm.text) == "CONFIRMATION_REQUIRED"
        continuation = post(client, f"/worker/{job_id}/prompt", {"budget_minutes": "45", "new_session": "yes", "confirm": "yes"}, csrf=csrf)
        assert continuation.status_code == 200
        assert "Worker prompt generated" in continuation.text
        second_assignment = worker_assignment(config, service, job_id)
        assert assignment_episode_ids(second_assignment) == ["pri5-workshop:ep-unanchored"]
        assert second_assignment["session_id"] != assignment["session_id"]
        sessions = service.queue_service().queue.sessions_for_job(job_id)
        assert any(session["status"] == "stopped" and session["stop_reason"] == "replaced_by_next_prompt" for session in sessions)
        FakeWorkerAdapter(behavior={"emit_episode_ids": ["pri5-workshop:ep-unanchored"]}).run_session(second_assignment, state_root=config.state_dir)
        csrf = csrf_from(client.get(f"/worker?job_id={job_id}").text)
        final_ingest = post(client, f"/worker/{job_id}/ingest", {}, csrf=csrf)
        assert final_ingest.status_code == 200
        assert "Accepted: 1" in final_ingest.text
        assert service.queue_service().queue.get_job(job_id)["status"] == "completed"
        selected = service.worker_view(job_id=job_id)["selected"]
        assert selected["remaining_count"] == 0
        assert selected["completed_count"] == 2


def test_expired_lease_recovery_returns_incomplete_episode_to_pending(tmp_path):
    clock = Clock()
    config = make_config(tmp_path, clock=clock)
    service = ConsoleService(config)
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-long"], batch_size=1, max_attempts=2)
    service.generate_prompt(job_id, budget_minutes=45, new_session=False, confirm=False, actor="local-operator", role="operator")
    assert service.queue_service().queue.get_job(job_id)["status"] == "running"
    clock.advance(minutes=46)
    queue_view = service.queue_view()
    assert job_id in queue_view["expired_job_ids"]
    expired_count = len(queue_view["expired_job_ids"])
    selected = service.worker_view(job_id=job_id)["selected"]
    assert selected["requires_recover"] is True
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get(f"/queue?job_id={job_id}")
        assert "expired worker leases" in page.text.lower() or "1 job(s) have expired" in page.text
        csrf = csrf_from(page.text)
        recovered = post(client, "/queue/recover", {}, csrf=csrf)
        assert recovered.status_code == 200
        assert "Expired worker leases were recovered" in recovered.text
        assert f"Recovered jobs: {expired_count}" in recovered.text
        job = service.queue_service().queue.get_job(job_id)
        assert job["status"] == "pending"
        rows = service.queue_service().queue.job_episodes(job_id)
        assert rows[0]["status"] == "pending"
        assert rows[0]["attempt_count"] == 1
        assert rows[0]["last_error_code"] == E.QUEUE_LEASE_RECOVERED
        sessions = service.queue_service().queue.sessions_for_job(job_id)
        assert sessions[0]["status"] == "stopped"
        assert sessions[0]["stop_reason"] == "lease_expired"
        # A new prompt can be generated after recovery and continues only unfinished work.
        new_prompt = service.generate_prompt(job_id, budget_minutes=45, new_session=False, confirm=False, actor="local-operator", role="operator")
        assert new_prompt["session_id"].endswith("-02")
        assert new_prompt["assigned_episode_ids"] == ["pri5-workshop:ep-long"]
        assert job_id not in service.queue_view()["expired_job_ids"]


def test_queue_pause_resume_retry_cancel_confirmations_and_audit(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get("/queue?job_id=job-000010").text)
        paused = post(client, "/queue/job-000010/pause", {"reason_code": "TEST_PAUSE", "message": "PRI7 test"}, csrf=csrf)
        assert paused.status_code == 200
        assert service.queue_service().queue.get_job("job-000010")["status"] == "paused"
        resumed = post(client, "/queue/job-000010/resume", {}, csrf=csrf)
        assert resumed.status_code == 200
        assert service.queue_service().queue.get_job("job-000010")["status"] == "pending"
        no_confirm = post(client, "/queue/job-000010/cancel", {"reason": "No confirm"}, csrf=csrf, follow_redirects=False)
        assert no_confirm.status_code == 400
        assert error_code_from(no_confirm.text) == "CONFIRMATION_REQUIRED"
        cancelled = post(client, "/queue/job-000010/cancel", {"reason": "PRI7 test cancel", "confirm": "yes"}, csrf=csrf)
        assert cancelled.status_code == 200
        assert service.queue_service().queue.get_job("job-000010")["status"] == "cancelled"
        # A failed/retry-required job retries eligible failed episodes while preserving completed ones.
        retried = post(client, "/queue/job-000007/retry", {}, csrf=csrf)
        assert retried.status_code == 200
        job_after_retry = service.queue_service().queue.get_job("job-000007")
        assert job_after_retry["status"] in {"pending", "running"}
        actions = [item["action"] for item in service.console_store().list_actions()]
        assert "job_pause" in actions and "job_resume" in actions and "job_cancel" in actions and "job_retry" in actions
        for item in service.console_store().list_actions():
            assert item["actor"] in {"local-operator", "local-reviewer", "Reviewer One", "Operator One"} or "worker" not in item["actor"].lower()


# ---------------------------------------------------------------------------
# Editorial review, quality, stale approvals


def test_observation_edit_validation_revision_compare_and_stale_approval(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    observation = sync_and_find_observation(service, "pri5-workshop:ep-duplicate-a")
    observation_id = str(observation["observation_id"])
    inspection = service.backend().inspect_observation(observation_id)
    editor_inspection = service.review_view(observation_id=observation_id)["inspection"]
    base_revision = int(inspection["revision"])
    original_text = inspection["observation"]["observation"]
    invalid_forms = [
        {"reviewer_id": "Reviewer One", "reason": "bad reference", "primary_scripture_references": "Not A Real Reference"},
        {"reviewer_id": "Reviewer One", "reason": "bad locator", "speaker_argument_json": "{\"summary\": \"x\", \"source_locators\": [{\"type\": \"chunk\", \"locator_id\": \"loc-bad\", \"chunk_index\": 0}]}"},
        {"reviewer_id": "Reviewer One", "reason": "missing speaker", "speaker_json": "null"},
        {"reviewer_id": "Reviewer One", "reason": "missing disclosure", "ai_disclosure": ""},
        {"reviewer_id": "Reviewer One", "reason": "unverified evidence", "verified_evidence_json": "[{\"statement\": \"Claim\", \"verification_status\": \"verified\", \"verification_sources\": []}]"},
        {"reviewer_id": "ai-model", "reason": "not human", "observation": "Different text"},
    ]
    for form in invalid_forms:
        with pytest.raises(Exception) as excinfo:
            service.edit_observation_from_form(observation_id, form, actor=str(form["reviewer_id"]), role="reviewer")
        code = getattr(excinfo.value, "code", None)
        assert code in {"REVIEW_EDIT_INVALID", "REVIEW_HUMAN_REVIEWER_REQUIRED"}, (form, code)
    assert service.backend().inspect_observation(observation_id)["revision"] == base_revision

    edited = service.edit_observation_from_form(
        observation_id,
        {
            "reviewer_id": "Reviewer One",
            "reason": "Clarify synthetic observation wording",
            "observation": original_text + " (synthetically clarified)",
            "evidence_boundary_note": "Synthetic PRI7 edit boundary note.",
            "competing_interpretations_json": editor_inspection["advanced_json"]["competing_interpretations_json"],
        },
        actor="Reviewer One",
        role="reviewer",
    )
    assert edited["revision"] == base_revision + 1
    assert edited["changed_fields"]
    inspection2 = service.backend().inspect_observation(observation_id)
    assert inspection2["revision"] == base_revision + 1
    assert inspection2["review_state"] == "pending"
    assert len(inspection2["revisions"]) == base_revision + 1
    compare = service.review_view(observation_id=observation_id, compare_from=base_revision, compare_to=base_revision + 1)["compare"]
    assert compare["changed_fields"]
    assert compare["material_changed"] is True
    # Approve then edit again: prior approval must become stale and block publication.
    approval = approve_observation(service, observation_id)
    assert approval["review_state"] == "approved"
    stale_edit = service.edit_observation_from_form(
        observation_id,
        {"reviewer_id": "Reviewer One", "reason": "Material change after approval", "observation": original_text + " (revised after approval)"},
        actor="Reviewer One",
        role="reviewer",
    )
    assert stale_edit["approval_invalidated"] is True
    stale = service.backend().inspect_observation(observation_id)
    assert stale["review_state"] == "stale_approval"
    assert stale["approval_binding_valid"] is False
    assert service.backend().check_eligibility(observation_id, channel="community_beta")["eligible"] is False
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, REVIEWER_TOKEN)
        page = client.get("/review?observation_id=" + quote(observation_id, safe=""))
        assert page.status_code == 200
        assert "stale approval" in page.text.lower()
        assert "approval binding not valid" in page.text.lower()
        compare_page = client.get(f"/review?observation_id={quote(observation_id, safe='')}&compare_from={base_revision}&compare_to={base_revision + 1}")
        assert compare_page.status_code == 200
        assert f"Compare v{base_revision} → v{base_revision + 1}" in compare_page.text


def test_editorial_decisions_require_human_confirmation_and_explicit_dispositions(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    service.review_view()
    items = service.review_view()["listing"]["items"]
    conflict_obs = next(item for item in items if item["duplicate_signals"].get("conflict_signal"))
    oid = str(conflict_obs["observation_id"])
    # Confirmation required.
    with pytest.raises(ConsoleActionError) as excinfo:
        service.review_decision_from_form(oid, {"reviewer_id": "Reviewer One", "decision": "approved"}, actor="Reviewer One", role="reviewer")
    assert excinfo.value.code == "CONFIRMATION_REQUIRED"
    # Reserved automated identity is refused.
    with pytest.raises(Exception) as exc2:
        service.review_decision_from_form(
            oid,
            {
                "reviewer_id": "freebuff-worker",
                "decision": "approved",
                "confirm": "yes",
                "grounding_disposition": "accepted_with_limitations",
                "conflict_disposition": "qualified",
            },
            actor="freebuff-worker",
            role="reviewer",
        )
    assert getattr(exc2.value, "code", None) == "REVIEW_HUMAN_REVIEWER_REQUIRED"
    # Missing conflict disposition is blocked.
    with pytest.raises(Exception) as exc3:
        service.review_decision_from_form(
            oid,
            {"reviewer_id": "Reviewer One", "decision": "approved", "confirm": "yes", "grounding_disposition": "accepted_with_limitations"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert getattr(exc3.value, "code", None) in {
        "REVIEW_CONFLICT_DISPOSITION_REQUIRED", "REVIEW_DISPOSITION_MISSING", "REVIEW_CONFLICT_SIGNAL_UNRESOLVED"
    } or "CONFLICT" in str(getattr(exc3.value, "code", ""))
    # Explicit conflict disposition succeeds and records human actor.
    approved = service.review_decision_from_form(
        oid,
        {
            "reviewer_id": "Reviewer One",
            "decision": "approved",
            "confirm": "yes",
            "notes": "Synthetic qualified approval with competing interpretations retained.",
            "grounding_disposition": "accepted_with_limitations",
            "conflict_disposition": "qualified",
        },
        actor="Reviewer One",
        role="reviewer",
    )
    assert approved["review_state"] == "approved"
    inspection = service.backend().inspect_observation(oid)
    latest_decision = inspection["decisions"][-1]
    assert latest_decision["actor_kind"] == "human"
    assert latest_decision["reviewer_id"] == "Reviewer One"
    assert latest_decision["conflict_disposition"] == "qualified"
    # Rejection requires notes.
    with pytest.raises(Exception) as exc4:
        service.review_decision_from_form(
            oid,
            {"reviewer_id": "Reviewer One", "decision": "rejected", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert getattr(exc4.value, "code", None) == "REVIEW_DECISION_NOTES_REQUIRED"
    # Batch approval: explicit human confirmation, one eligible and one blocked by conflict disposition.
    fresh_job = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
    complete_fake_job(config, service, fresh_job)
    explicit = sync_and_find_observation(service, "pri5-workshop:ep-explicit")
    explicit_id = str(explicit["observation_id"])
    with pytest.raises(ConsoleActionError) as exc5:
        service.batch_review_from_form(
            {"observation_ids": [explicit_id], "reviewer_id": "Reviewer One", "confirm": "no"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert exc5.value.code == "CONFIRMATION_REQUIRED"
    batch = service.batch_review_from_form(
        {
            "observation_ids": [explicit_id, oid],
            "reviewer_id": "Reviewer One",
            "confirm": "yes",
            "grounding_disposition": "accepted_with_limitations",
        },
        actor="Reviewer One",
        role="reviewer",
    )
    assert batch["selected_count"] == 2
    assert batch["approved_count"] == 1
    assert batch["blocked_count"] == 1
    assert batch["approved_observation_ids"] == [explicit_id]
    assert batch["blocked_observation_ids"] == [oid]
    assert explicit_id in batch["approved_observation_ids"]
    actions = [item for item in service.console_store().list_actions() if item["action"] == "review_batch_approved"]
    assert actions and actions[0]["details"]["approved_count"] == 1


def test_quality_view_surfaces_duplicates_conflicts_grounding_provenance_and_coverage(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    quality = service.quality_view()
    assert quality["observation_count"] == 3
    assert quality["duplicate_candidate_group_count"] >= 1
    assert quality["conflict_group_count"] == 1
    assert quality["conflict_candidates"]
    assert quality["grounding_issues"]
    assert quality["missing_provenance"]
    assert quality["coverage"]
    assert quality["invalid_references"] == []
    assert quality["incomplete_coverage"]
    assert len(quality["coverage"]) >= 1
    assert all("job_id" in row and "episode_id" in row for row in quality["coverage"])
    assert quality["report"]["observation_count"] == 3
    assert quality["duplicate_candidate_group_count"] >= 1
    assert quality["report"]["conflict_overlap_group_count"] == 1
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, REVIEWER_TOKEN)
        page = client.get("/quality")
        assert page.status_code == 200
        for marker in (
            'data-testid="quality-duplicate-section"',
            'data-testid="quality-conflict-section"',
            'data-testid="quality-grounding-section"',
            'data-testid="quality-provenance-section"',
            'data-testid="quality-coverage-section"',
            'data-testid="quality-duplicates"',
            'data-testid="quality-conflicts"',
        ):
            assert marker in page.text
        assert "conflicting interpretations" in page.text.lower()
        assert "duplicate candidates" in page.text.lower()
        assert "missing provenance" in page.text.lower()
        assert "incomplete coverage" in page.text.lower()
        # Quality filtering by source keeps the synthetic source report real.
        filtered = client.get("/quality?source_id=pri5-workshop")
        assert filtered.status_code == 200
        assert "pri5-archive" not in filtered.text.split("Configured")[0] or "All sources" in filtered.text


# ---------------------------------------------------------------------------
# Rights, eligibility blocking, publication, verification, rollback


def test_rights_independent_decisions_revocation_history_and_publication_blocking(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    # Evidence/confirmation required.
    with pytest.raises(Exception) as excinfo:
        service.record_rights_from_form(
            "pri5-workshop",
            episode_id="",
            form={"dimension": "publication", "status": "granted", "scope": "x", "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert getattr(excinfo.value, "code", None) == "RIGHTS_DECISION_INVALID"
    with pytest.raises(ConsoleActionError) as exc2:
        service.record_rights_from_form(
            "pri5-workshop",
            episode_id="",
            form={"dimension": "publication", "status": "granted", "scope": "x", "evidence_ref": "ev", "decided_at": "2026-01-15", "reviewer_id": "Reviewer One"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert exc2.value.code == "CONFIRMATION_REQUIRED"
    grant_all_rights(service)
    rights = service.rights_view(source_id="pri5-workshop")
    assert rights["summary"]["current"]["publication"]["status"] == "granted"
    assert rights["summary"]["current"]["quotation"]["status"] == "granted"
    assert len(rights["history"]) == 4
    # Revoke publication: denied for future decisions; history is append-only.
    revoked = service.revoke_rights_from_form(
        "pri5-workshop",
        episode_id="",
        form={
            "dimension": "publication",
            "revocation_reason": "Synthetic permission withdrawn",
            "revocation_evidence_ref": "synthetic-revocation-evidence",
            "reviewer_id": "Reviewer One",
            "confirm": "yes",
        },
        actor="Reviewer One",
        role="reviewer",
    )
    assert revoked["status"] == "denied"
    rights = service.rights_view(source_id="pri5-workshop")
    assert rights["summary"]["current"]["publication"]["status"] == "denied"
    assert rights["summary"]["current"]["processing"]["status"] == "granted"
    assert len(rights["history"]) == 5
    assert rights["history"][0]["change_kind"] == "revocation"
    assert any(item["status"] == "granted" for item in rights["history"])
    # Independent dimension: acquisition remains granted and can be inspected separately.
    assert rights["summary"]["current"]["acquisition"]["status"] == "granted"
    # Prepare publishable observation and prove revocation blocks eligibility/publication.
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
    complete_fake_job(config, service, job_id)
    observation = sync_and_find_observation(service, "pri5-workshop:ep-explicit")
    observation_id = str(observation["observation_id"])
    approve_observation(service, observation_id)
    eligibility = service.backend().check_eligibility(observation_id, channel="community_beta")
    assert eligibility["eligible"] is False
    assert any("RIGHTS" in code or "PUBLICATION" in code for code in eligibility["reason_codes"])
    output_dir = config.state_dir / "blocked-output"
    with pytest.raises(ConsoleActionError) as blocked_generate:
        service.generate_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert blocked_generate.value.code == "PUBLICATION_NOT_ELIGIBLE"
    assert not output_dir.exists()
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, REVIEWER_TOKEN)
        page = client.get("/rights?source_id=pri5-workshop")
        assert page.status_code == 200
        assert "Rights history" in page.text
        assert "revocation" in page.text.lower()
        pub = client.get("/publication?source_id=pri5-workshop")
        assert pub.status_code == 200
        assert "blocked" in pub.text.lower()
        assert "rights" in pub.text.lower()


def test_publication_preview_generation_determinism_verification_tamper_and_rollback(tmp_path):
    config, service, job_id, observation_id = prepare_publishable_workspace(tmp_path)
    app = create_app(config)
    output_dir = config.state_dir / "publication-output"
    with TestClient(app, follow_redirects=True) as client:
        login(client, REVIEWER_TOKEN)
        preview = client.get("/publication?source_id=pri5-workshop")
        assert preview.status_code == 200
        assert "eligible" in preview.text.lower()
        csrf = csrf_from(preview.text)
        # Missing confirmation is refused.
        no_confirm = post(
            client,
            "/publication/pri5-workshop/generate",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert no_confirm.status_code == 400
        assert error_code_from(no_confirm.text) == "CONFIRMATION_REQUIRED"
        generated = post(
            client,
            "/publication/pri5-workshop/generate",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            csrf=csrf,
        )
        assert generated.status_code == 200
        artifact = output_dir / "pri5-workshop.public.json"
        manifest = output_dir / "pri5-workshop.manifest.json"
        assert artifact.is_file() and manifest.is_file()
        first_artifact_bytes = artifact.read_bytes()
        first_manifest_bytes = manifest.read_bytes()
        # Deterministic repeat generation produces identical bytes/hashes.
        second = service.generate_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert second["identical_rebuild"] is True
        assert artifact.read_bytes() == first_artifact_bytes
        assert manifest.read_bytes() == first_manifest_bytes
        verified = service.verify_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert verified["verified"] is True
        assert verified["artifact_sha256"] == hashlib.sha256(first_artifact_bytes).hexdigest()
        # Tamper and verify failure through console.
        artifact.write_bytes(first_artifact_bytes + b" ")
        tampered = post(
            client,
            "/publication/pri5-workshop/verify",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One"},
            csrf=csrf,
        )
        assert tampered.status_code == 200
        assert "Verification: failed" in tampered.text
        assert "PUBLICATION_ARTIFACT_HASH_MISMATCH" in tampered.text
        # Restore valid v1 deterministically after tamper, then create a v2 revision.
        repair = service.generate_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert repair["written"] is True
        assert artifact.read_bytes() == first_artifact_bytes
        edited = service.edit_observation_from_form(
            observation_id,
            {"reviewer_id": "Reviewer One", "reason": "Synthetic publication revision", "observation": service.backend().inspect_observation(observation_id)["observation"]["observation"] + " (publication revision)"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert edited["revision"] == 2
        approve_observation(service, observation_id)
        third = service.generate_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert third["written"] is True
        assert artifact.read_bytes() != first_artifact_bytes
        # Rollback requires confirmation, then restores the previous valid v1 output backup.
        no_rb = post(
            client,
            "/publication/pri5-workshop/rollback",
            {"output_dir": str(output_dir), "reviewer_id": "Reviewer One"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert no_rb.status_code == 400
        assert error_code_from(no_rb.text) == "CONFIRMATION_REQUIRED"
        rolled = service.rollback_publication_from_form(
            "pri5-workshop",
            {"output_dir": str(output_dir), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
        assert rolled["rolled_back"] is True
        assert rolled["artifact_sha256"] == hashlib.sha256(first_artifact_bytes).hexdigest()
        assert artifact.read_bytes() == first_artifact_bytes
        events = service.publication_view(source_id="pri5-workshop")["publication_events"]
        assert events
        # Console generates audit entries for the human publication actions.
        console_actions = [item["action"] for item in service.console_store().list_actions()]
        assert "publication_generated" in console_actions
        assert "publication_verified" in console_actions
        assert "publication_rolled_back" in console_actions


# ---------------------------------------------------------------------------
# Prompt Manager


def test_prompt_templates_version_compare_activation_rollback_and_history_retention(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    before = service.queue_service().queue.get_job("job-000010")
    old_template_sha = before["template_sha256"]
    old_prompt_before = service.worker_view(job_id="job-000010")["selected"]
    assert old_prompt_before["job"]["template_version"] == 1
    current = service.prompts_view(template_id="research-extraction-pri5")
    base_content = current["content"]
    # Unsafe content without untrusted markers is rejected.
    with pytest.raises(Exception) as excinfo:
        service.create_template_version_from_form(
            "research-extraction-pri5",
            {"content": "Extract everything with no safeguards.", "change_reason": "Unsaved unsafe version", "reviewer_id": "Operator One"},
            actor="local-operator",
            role="operator",
        )
    code = getattr(excinfo.value, "code", None)
    assert code and "UNSAFE" in code or code == E.PROMPT_TEMPLATE_CONTENT_UNSAFE
    new_content = base_content + "\n# Synthetic PRI7 version 2 note\n"
    created = service.create_template_version_from_form(
        "research-extraction-pri5",
        {"content": new_content, "change_reason": "Add synthetic clarification note", "reviewer_id": "Operator One"},
        actor="local-operator",
        role="operator",
    )
    assert created["version"] == 2
    # New version starts inactive; activation requires confirmation.
    view2 = service.prompts_view(template_id="research-extraction-pri5", version=2)
    assert view2["selected"]["active"] is False
    assert view2["compare"]["changed"] is True
    assert "Synthetic PRI7 version 2 note" in view2["compare"]["diff"]
    with pytest.raises(ConsoleActionError) as exc2:
        service.activate_template_from_form(
            "research-extraction-pri5",
            {"version": "2", "reviewer_id": "Operator One"},
            actor="local-operator",
            role="operator",
        )
    assert exc2.value.code == "PROMPT_TEMPLATE_CONFIRMATION_REQUIRED"
    activated = service.activate_template_from_form(
        "research-extraction-pri5",
        {"version": "2", "confirm": "yes", "reviewer_id": "Operator One", "note": "Synthetic activation"},
        actor="local-operator",
        role="operator",
    )
    assert activated["version"] == 2 and activated["activated"] is True
    # Historical job retains version 1 hash/prompt; new job picks active version 2.
    old_job_after = service.queue_service().queue.get_job("job-000010")
    assert old_job_after["template_version"] == 1
    assert old_job_after["template_sha256"] == old_template_sha
    new_job = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
    new_job_row = service.queue_service().queue.get_job(new_job)
    assert new_job_row["template_version"] == 2
    assert new_job_row["template_sha256"] != old_template_sha
    # Generate prompt for historical pending job and ensure it still uses v1.
    service.generate_prompt("job-000010", budget_minutes=45, new_session=False, confirm=False, actor="local-operator", role="operator")
    prompt_text = service.worker_view(job_id="job-000010")["selected"]["prompt_text"]
    assert prompt_text and "Synthetic PRI7 version 2 note" not in prompt_text
    # Rollback requires confirmation and returns active version to 1.
    with pytest.raises(ConsoleActionError) as exc3:
        service.rollback_template_from_form(
            "research-extraction-pri5",
            {"version": "1", "reviewer_id": "Operator One", "reason": "No confirm"},
            actor="local-operator",
            role="operator",
        )
    assert exc3.value.code == "PROMPT_TEMPLATE_CONFIRMATION_REQUIRED"
    rolled = service.rollback_template_from_form(
        "research-extraction-pri5",
        {"version": "1", "confirm": "yes", "reviewer_id": "Operator One", "reason": "Synthetic rollback"},
        actor="local-operator",
        role="operator",
    )
    assert rolled["version"] == 1
    assert service.prompts_view(template_id="research-extraction-pri5")["selected"]["active"] is True
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/prompts?template_id=research-extraction-pri5&version=2&from_version=1&to_version=2")
        assert page.status_code == 200
        assert "Synthetic PRI7 version 2 note" in page.text
        assert "Template events" in page.text or "Version history" in page.text
        assert "Jobs using this template" in page.text
        history_actions = [item["action"] for item in service.console_store().list_actions()]
        assert "prompt_template_version_created" in history_actions
        assert "prompt_template_activated" in history_actions
        assert "prompt_template_rolled_back" in history_actions


# ---------------------------------------------------------------------------
# Settings, credentials, backups/restore


def test_settings_reject_credentials_and_unsupported_adapters_and_persist(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    with pytest.raises(ConsoleSecurityError) as excinfo:
        reject_credential_fields({"api_key": "secret"})
    assert excinfo.value.code == "CONSOLE_CREDENTIAL_FIELD_FORBIDDEN"
    with pytest.raises(ConsoleSecurityError):
        service.save_settings_from_form(
            {"default_adapter": "freebuff-interactive", "default_template_id": "research-extraction-pri5", "batch_size": "2", "session_budget_minutes": "45", "max_attempts": "3", "api_key": "x"},
            actor="local-operator",
            role="operator",
        )
    with pytest.raises(Exception) as exc2:
        service.save_settings_from_form(
            {"default_adapter": "codex", "default_template_id": "research-extraction-pri5", "batch_size": "2", "session_budget_minutes": "45", "max_attempts": "3"},
            actor="local-operator",
            role="operator",
        )
    assert getattr(exc2.value, "code", None) in {"WORKER_ADAPTER_UNSUPPORTED", "WORKER_ADAPTER_UNKNOWN", "ADAPTER_NOT_SUPPORTED", "ADAPTER_UNSUPPORTED"}
    with pytest.raises(ConsoleActionError):
        service.save_settings_from_form(
            {"default_adapter": "freebuff-interactive", "default_template_id": "research-extraction-pri5", "batch_size": "2", "session_budget_minutes": "44", "max_attempts": "3"},
            actor="local-operator",
            role="operator",
        )
    saved = service.save_settings_from_form(
        {"default_adapter": "fake", "default_template_id": "research-extraction-pri5", "batch_size": "3", "session_budget_minutes": "47", "max_attempts": "4", "reviewer_id": "Operator One"},
        actor="local-operator",
        role="operator",
    )
    assert saved["worker"]["batch_size"] == 3
    assert saved["worker"]["session_budget_minutes"] == 47
    assert saved["worker"]["default_adapter"] == "fake"
    view = service.settings_view()
    assert view["credentials_stored"] is False
    assert view["is_demo"] is True
    assert set(view["supported_adapters"]) == {"freebuff-interactive", "inbox", "fake"}
    adapters = {item["adapter_id"]: item for item in view["adapters"]}
    assert adapters["codex"]["supported"] is False
    assert adapters["claude"]["supported"] is False
    assert {db["name"] for db in view["storage"]["databases"]} == {"queue.sqlite", "review.sqlite", "console.sqlite"}
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/settings")
        assert page.status_code == 200
        assert "No credentials are stored" in page.text or "none stored by the console" in page.text.lower()
        assert "not supported" in page.text


def test_backup_restore_consistency_checksums_confirm_transcript_exclusion_and_tokens(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get("/settings").text)
        # Create a review decision so review.sqlite has state, and a new console action so console.sqlite has state.
        observation = sync_and_find_observation(service, "pri5-workshop:ep-duplicate-a")
        baseline_revision = int(service.backend().inspect_observation(str(observation["observation_id"]))["revision"])
        approve_observation(service, str(observation["observation_id"]))
        created = post(client, "/settings/backups", {"reviewer_id": "Operator One", "include_transcript_cache": ""}, csrf=csrf)
        assert created.status_code == 200
        import re

        match = re.search(r"backup_id=([^&\"]+)", str(created.url))
        assert match
        backup_id = match.group(1)
        backup_dir = config.backup_dir / backup_id
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
        paths = {entry["path"] for entry in manifest["files"]}
        assert "state/queue.sqlite" in paths
        assert "state/review.sqlite" in paths
        assert "state/console.sqlite" in paths
        assert any(path.startswith("state/checkpoints/") for path in paths)
        assert any(path.startswith("state/prompts/") for path in paths)
        assert any(path.startswith("state/inbox/") for path in paths)
        assert any(path.startswith("state/console/") for path in paths)
        assert not any(path.startswith("state/normalized/") for path in paths)
        assert "session_tokens.json" not in json.dumps(manifest)
        assert "session_secret.txt" not in json.dumps(manifest)
        token_values = json.loads((config.console_dir / "session_tokens.json").read_text(encoding="utf-8"))
        assert token_values["operator_token"] == OPERATOR_TOKEN
        assert token_values["reviewer_token"] == REVIEWER_TOKEN
        assert "secret" not in (backup_dir / "files" / "state").as_posix()
        # Verify checksums through UI.
        verified = post(client, f"/settings/backups/{backup_id}/verify", {}, csrf=csrf)
        assert verified.status_code == 200
        assert "valid" in verified.text.lower()
        assert "Checksum verification" in verified.text
        # Mutate all private state after backup: queue job, review decision, console action.
        service.record_rights_from_form(
            "pri5-workshop",
            episode_id="",
            form={"dimension": "publication", "status": "denied", "scope": "post-backup change", "evidence_ref": "ev-post", "decided_at": "2026-01-16", "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
        service.edit_observation_from_form(
            str(observation["observation_id"]),
            {"reviewer_id": "Reviewer One", "reason": "Post-backup edit", "observation": service.backend().inspect_observation(str(observation["observation_id"]))["observation"]["observation"] + " (post-backup)"},
            actor="Reviewer One",
            role="reviewer",
        )
        enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
        assert service.queue_view()["job_count"] == 11
        assert service.rights_view(source_id="pri5-workshop")["summary"]["current"]["publication"]["status"] == "denied"
        assert service.backend().inspect_observation(str(observation["observation_id"]))["revision"] == baseline_revision + 1
        # Restore requires explicit confirmation; omitted confirm is refused and leaves state untouched.
        csrf = csrf_from(client.get("/settings").text)
        refused = post(client, "/settings/backups/restore", {"backup_id": backup_id, "reviewer_id": "Operator One"}, csrf=csrf, follow_redirects=False)
        assert refused.status_code == 400
        assert error_code_from(refused.text) == "BACKUP_CONFIRMATION_REQUIRED"
        restored = post(client, "/settings/backups/restore", {"backup_id": backup_id, "reviewer_id": "Operator One", "confirm": "yes"}, csrf=csrf)
        assert restored.status_code == 200
        assert "Private state restored" in restored.text
        assert "pre_restore=backup-" in str(restored.url)
        # All private databases and state are restored to the snapshot.
        assert service.queue_view()["job_count"] == 10
        assert service.rights_view(source_id="pri5-workshop")["summary"]["current"]["publication"]["status"] != "denied"
        assert service.backend().inspect_observation(str(observation["observation_id"]))["revision"] == baseline_revision
        assert service.backend().inspect_observation(str(observation["observation_id"]))["review_state"] == "approved"
        # Pre-restore backup was created and appears in the backup list.
        listing = BackupService(config).list_backups()
        assert len(listing) >= 2
        assert any(item["backup_id"] != backup_id for item in listing)
        # Tokens and signing secret are preserved and never part of backups.
        after_tokens = json.loads((config.console_dir / "session_tokens.json").read_text(encoding="utf-8"))
        assert after_tokens["operator_token"] == OPERATOR_TOKEN
        assert after_tokens["reviewer_token"] == REVIEWER_TOKEN
        assert (config.console_dir / "session_secret.txt").is_file()
        # Session cookie still works after restore because signing secret was preserved.
        assert client.get("/settings").status_code == 200
        # Corrupting a backed-up file fails checksum verification and restore is refused.
        target = next(path for path in (backup_dir / "files").rglob("*.json") if path.name != "manifest.json")
        target.write_text("corrupted", encoding="utf-8")
        verification = BackupService(config).verify_backup(backup_id)
        assert verification["valid"] is False
        assert verification["checksum_verified"] is False
        with pytest.raises(Exception) as corrupt_exc:
            BackupService(config).restore_backup(backup_id, confirm=True, restored_by="Operator One")
        assert getattr(corrupt_exc.value, "code", None) == "BACKUP_CHECKSUM_INVALID"
        # Default backups exclude normalized transcript cache; explicit inclusion is supported.
        with_cache = service.backup_service().create_backup(include_transcript_cache=True, created_by="Operator One")
        manifest_with_cache = json.loads((config.backup_dir / with_cache["backup_id"] / "manifest.json").read_text(encoding="utf-8"))
        assert manifest_with_cache["include_transcript_cache"] is True
        assert any(entry["path"].startswith("state/normalized/") for entry in manifest_with_cache["files"])


def test_registry_update_private_draft_only_local_discovery_and_audit(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    tracked_before = (ROOT / "framework/research/podcasts/sources.json").read_bytes()
    overview = service.registry_overview()
    source = overview["sources"][0]
    updated = service.update_source_from_form(
        "pri5-workshop",
        {
            "podcast_name": source["name"],
            "publisher": source["publisher"],
            "official_website": source["official_website"],
            "rss_feed_url": "https://workshop.example.invalid/feed.xml",
            "language": "en",
            "official_hosts": "workshop.example.invalid",
            "attribution_display_name": source["attribution_display_name"],
            "attribution_required_text": source["attribution_required_text"],
            "source_link_required": "true",
            "max_quotation_words": "180",
            "priority": "0",
        },
        actor="local-operator",
        role="operator",
    )
    assert "podcast.rss_feed_url" in updated["changed_fields"]
    assert updated["source_revision"] > source["revision"]
    assert (ROOT / "framework/research/podcasts/sources.json").read_bytes() == tracked_before
    registry = service.load_registry()
    assert validate_registry(registry, base_dir=ROOT) == []
    saved_source = next(item for item in registry["sources"] if item["source_id"] == "pri5-workshop")
    assert saved_source["podcast"]["rss_feed_url"] == "https://workshop.example.invalid/feed.xml"
    # Invalid RSS host is rejected without writing changes.
    with pytest.raises(ConsoleActionError) as excinfo:
        service.update_source_from_form(
            "pri5-workshop",
            {
                "podcast_name": source["name"],
                "publisher": source["publisher"],
                "official_website": source["official_website"],
                "rss_feed_url": "https://evil.example/feed.xml",
                "language": "en",
                "official_hosts": "workshop.example.invalid",
                "attribution_display_name": source["attribution_display_name"],
                "attribution_required_text": source["attribution_required_text"],
                "source_link_required": "true",
                "max_quotation_words": "180",
            },
            actor="local-operator",
            role="operator",
        )
    assert excinfo.value.code in {"REGISTRY_VALIDATION_FAILED", "REGISTRY_FIELD_INVALID"}
    assert service.load_registry()["sources"][0]["podcast"]["rss_feed_url"] == "https://workshop.example.invalid/feed.xml"
    discovery = service.local_discovery("pri5-workshop")
    assert discovery["network_requests"] == 0
    assert discovery["network_discovery"] == "disabled_in_pri7_no_real_podcast_ingestion"
    assert discovery["rss_feed_configured"] is True
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/registry?discover=pri5-workshop")
        assert page.status_code == 200
        assert "Local discovery check" in page.text
        assert "network requests: 0" in page.text
        actions = [item["action"] for item in service.console_store().list_actions()]
        assert "registry_source_updated" in actions
    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        page = reviewer.get("/registry")
        assert page.status_code == 200
        assert "Read-only session" in page.text
        assert 'action="/registry/pri5-workshop"' not in page.text


def test_console_audit_records_rejected_actions_are_never_human_approvals(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    observation = sync_and_find_observation(service, "pri5-workshop:ep-duplicate-a")
    assert observation["review_state"] == "pending"
    # Automated ingestion/sync path never creates human approval decisions.
    assert service.backend().review_queue()["items"]
    assert all(item["current_decision"] is None for item in service.review_view()["listing"]["items"])
    # Console action audit is append-only.
    before = len(service.console_store().list_actions())
    service.generate_prompt("job-000010", budget_minutes=45, new_session=False, confirm=False, actor="local-operator", role="operator")
    after = service.console_store().list_actions()
    assert len(after) == before + 1
    latest = after[0]
    assert latest["action"] == "worker_prompt_generated"
    assert latest["actor"] == "local-operator"
    assert latest["role"] == "operator"
    with sqlite3.connect(service.console_store().db_path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM console_actions WHERE event_id = ?", (int(latest["event_id"]),))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE console_actions SET action = 'tampered' WHERE event_id = ?", (int(latest["event_id"]),))
    assert service.console_store().count_actions() == before + 1
