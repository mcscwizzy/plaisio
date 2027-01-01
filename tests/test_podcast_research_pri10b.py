"""PRI10B tests for the guided PLAISIO Research Studio UX.

All tests use isolated temporary private state and synthetic fixtures. They do
not run Freebuff, touch real podcast data, modify CKL scholarship, or publish.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from framework.research.podcasts import FakeWorkerAdapter
from framework.research.podcasts import errors as E
from framework.research.podcasts.storage import safe_join
from tools.research_console.app import create_app
from tools.research_console.service import ConsoleActionError, ConsoleService
from tests.test_podcast_research_pri7 import (
    Clock,
    OPERATOR_TOKEN,
    REVIEWER_TOKEN,
    approve_observation,
    csrf_from,
    enqueue_fake_job,
    error_code_from,
    login,
    make_config,
    post,
    sync_and_find_observation,
    worker_assignment,
)

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://testserver"


def _nav_labels(html: str, css_class: str = "primary-nav") -> list[str]:
    nav_match = re.search(
        rf'<nav class="{re.escape(css_class)}"[^>]*>(.*?)</nav>', html, re.S
    )
    assert nav_match, f"{css_class} not found"
    return [
        re.sub(r"<[^>]+>", "", label).strip()
        for label in re.findall(r"<a[^>]*>(.*?)</a>", nav_match.group(1), re.S)
    ]


def _sqlite_snapshot(config: Any) -> dict[str, bytes]:
    snapshot: dict[str, bytes] = {}
    for path in sorted(config.state_dir.glob("*.sqlite")):
        snapshot[path.name] = path.read_bytes()
    return snapshot


def _inbox_dir(config: Any, job_id: str) -> Path:
    return safe_join(config.state_dir, "inbox", job_id)


def test_navigation_has_six_primary_sections_and_preserves_existing_routes(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        dashboard = client.get("/")
        assert dashboard.status_code == 200
        assert _nav_labels(dashboard.text) == [
            "Dashboard",
            "Podcasts",
            "Research",
            "Review",
            "Publish",
            "Settings",
        ]
        assert "<h1>Dashboard</h1>" in dashboard.text
        assert 'data-testid="dashboard-continue"' in dashboard.text
        assert "Continue Research" in dashboard.text
        for testid in ("stat-sources", "stat-jobs", "stat-review", "stat-errors"):
            assert f'data-testid="{testid}"' in dashboard.text
        assert service.overview()["job_count"] == 10

        # Advanced views remain discoverable under the relevant section.
        expected_advanced = {
            "/podcasts": ["Podcast Registry", "Episodes (advanced)"],
            "/research": ["Job Queue (advanced)", "Worker Manager (advanced)"],
            "/publish": [
                "Rights Management",
                "Publication output",
                "Git Publication",
            ],
            "/settings": [
                "Research Quality",
                "Prompt Manager",
                "Synthetic Smoke Test",
            ],
        }
        for path, labels in expected_advanced.items():
            page = client.get(path)
            assert page.status_code == 200, path
            assert _nav_labels(page.text, "secondary-nav") == labels, path

        # Existing routes and capabilities remain available with the parent section active.
        legacy_pages = {
            "/registry": "Podcasts",
            "/episodes": "Podcasts",
            "/queue": "Research",
            "/worker": "Research",
            "/review": "Review",
            "/quality": "Settings",
            "/rights": "Publish",
            "/publication": "Publish",
            "/git": "Publish",
            "/prompts": "Settings",
            "/settings": "Settings",
        }
        for path, active_label in legacy_pages.items():
            page = client.get(path)
            assert page.status_code == 200, path
            active_match = re.search(
                r'<nav class="primary-nav".*?<a[^>]*aria-current="page"[^>]*>(.*?)</a>',
                page.text,
                re.S,
            )
            assert active_match, path
            assert re.sub(r"<[^>]+>", "", active_match.group(1)).strip() == active_label, path

    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        for path in ("/podcasts", "/research", "/review", "/publish", "/settings/smoke"):
            assert reviewer.get(path).status_code == 200, path


def test_guided_research_states_next_actions_and_documented_prompt_commands(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    workflow = service.research_workflow_view(job_id="job-000010")
    assert workflow["state"] == "prepare_research"
    assert workflow["next_action"]["kind"] == "prepare"
    assert workflow["next_action"]["form_action"] == "/research/job-000010/prepare"

    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/research?job_id=job-000010")
        assert page.status_code == 200
        assert 'data-testid="workflow-state" data-state="prepare_research"' in page.text
        assert 'data-testid="next-action"' in page.text
        assert 'action="/research/job-000010/prepare"' in page.text
        assert 'id="research-prompt-text"' not in page.text
        for label in (
            "Select Episodes",
            "Prepare Research",
            "Run Freebuff",
            "Import Results",
            "Review Observations",
        ):
            assert label in page.text

        csrf = csrf_from(page.text)
        prepared = post(
            client,
            "/research/job-000010/prepare",
            {"budget_minutes": "45"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert prepared.status_code == 303
        assert "notice=prompt_generated" in prepared.headers["location"]
        running = client.get(prepared.headers["location"])
        assert running.status_code == 200
        assert 'data-testid="workflow-state" data-state="run_freebuff"' in running.text
        assert 'data-testid="run-freebuff"' in running.text
        assert 'id="research-prompt-text"' in running.text
        assert 'id="terminal-command"' in running.text
        command_match = re.search(
            r'<input id="terminal-command"[^>]*value="([^"]+)"', running.text
        )
        assert command_match and command_match.group(1) == "freebuff --cwd ."
        assert "Copy Prompt" in running.text
        assert "Copy launch command" in running.text
        assert "documented_flags" not in running.text
        for flag in ("--continue", "--cwd", "--trust-agents", "--version", "--help"):
            assert flag in running.text
        assert "never executes Freebuff" in running.text
        assert "does not prove" in running.text or "cannot see or control" in running.text
        assert 'data-poll-url="/research/poll?job_id=job-000010"' in running.text
        assert 'data-poll-limit="10"' in running.text
        copy_button = re.search(
            r'<button[^>]*data-copy-target="research-prompt-text"[^>]*>', running.text
        )
        assert copy_button
        assert "Prompt copied to clipboard." not in running.text  # status starts empty

        # Other workflow states show one obvious next action.
        review_page = client.get("/research?job_id=job-000001")
        assert 'data-state="review_observations"' in review_page.text
        assert 'data-action-kind="link"' in review_page.text
        complete_page = client.get("/research?job_id=job-000008")
        assert 'data-state="complete"' in complete_page.text
        assert "cancelled" in complete_page.text.lower()
        continue_page = client.get("/research?job_id=job-000005")
        assert 'data-state="continue_research"' in continue_page.text
        assert "paused" in continue_page.text.lower()
        assert 'data-action-kind="continue"' in continue_page.text
        assert "unfinished episodes" in continue_page.text.lower()

        # Copy helper and bounded polling are local scripts only, with no remote assets.
        script = client.get("/static/console.js")
        assert script.status_code == 200
        assert "navigator.clipboard.writeText" in script.text
        assert "[data-poll-url]" in script.text
        assert "data-poll-limit" in script.text
        assert "never writes and" in script.text
        assert "attempts >= limit" in script.text


def test_empty_error_and_recovery_states(tmp_path):
    empty_config = make_config(tmp_path / "empty", demo=False)
    empty_service = ConsoleService(empty_config)
    empty_view = empty_service.research_workflow_view()
    assert empty_view["state"] == "select_episodes"
    assert empty_view["empty_state"] is True
    assert empty_service.podcasts_view()["selectable_count"] == 0
    empty_app = create_app(empty_config)
    with TestClient(empty_app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/research")
        assert page.status_code == 200
        assert 'data-testid="research-empty"' in page.text
        assert "Select episodes" in page.text
        search = client.get("/podcasts?q=no-such-podcast-xyz")
        assert search.status_code == 200
        assert 'data-testid="podcast-empty"' in search.text
        poll = client.get("/research/poll?job_id=missing-job")
        assert poll.status_code == 404
        assert poll.json()["code"] == "QUEUE_JOB_UNKNOWN"
        missing_poll = client.get("/research/poll")
        assert missing_poll.status_code == 400

    clock = Clock()
    config = make_config(tmp_path / "recovery", clock=clock)
    service = ConsoleService(config)
    job_id = enqueue_fake_job(
        service, episode_ids=["pri5-workshop:ep-long"], batch_size=1, max_attempts=2
    )
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get(f"/research?job_id={job_id}").text)
        prepared = post(client, f"/research/{job_id}/prepare", {"budget_minutes": "45"}, csrf=csrf)
        assert prepared.status_code == 200
        assert service.queue_service().queue.get_job(job_id)["status"] == "running"
        clock.advance(minutes=46)
        expired_page = client.get(f"/research?job_id={job_id}")
        assert 'data-state="continue_research"' in expired_page.text
        assert "lease expired" in expired_page.text.lower()
        assert "does not prove an external Freebuff process is running" in expired_page.text
        assert 'action="/research/recover"' in expired_page.text
        assert f'action="/research/{job_id}/continue"' not in expired_page.text
        csrf = csrf_from(expired_page.text)
        recovered = post(client, "/research/recover", {"job_id": job_id}, csrf=csrf)
        assert recovered.status_code == 200
        assert "Expired worker leases were recovered" in recovered.text
        rows = service.queue_service().queue.job_episodes(job_id)
        assert rows[0]["status"] == "pending"
        assert rows[0]["attempt_count"] == 1
        assert rows[0]["last_error_code"] == E.QUEUE_LEASE_RECOVERED
        after_recover = client.get(f"/research?job_id={job_id}")
        assert 'data-state="continue_research"' in after_recover.text
        assert f'action="/research/{job_id}/continue"' in after_recover.text
        csrf = csrf_from(after_recover.text)
        assert "data-confirm-checkbox" not in after_recover.text
        continued = post(
            client,
            f"/research/{job_id}/continue",
            {"budget_minutes": "45"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert continued.status_code == 303
        assert "notice=prompt_generated" in continued.headers["location"]
        # Starting another session while one is active still requires explicit confirmation.
        active_job = enqueue_fake_job(
            service, episode_ids=["pri5-workshop:ep-unanchored"], batch_size=1
        )
        service.generate_prompt(
            active_job,
            budget_minutes=45,
            new_session=False,
            confirm=False,
            actor="Operator One",
            role="operator",
        )
        active_page = client.get(f"/research?job_id={active_job}")
        active_csrf = csrf_from(active_page.text)
        active_no_confirm = post(
            client,
            f"/research/{active_job}/continue",
            {"budget_minutes": "45"},
            csrf=active_csrf,
            follow_redirects=False,
        )
        assert active_no_confirm.status_code == 400
        assert error_code_from(active_no_confirm.text) == "CONFIRMATION_REQUIRED"
        assert service.queue_service().queue.get_job(job_id)["status"] == "running"
        sessions = service.queue_service().queue.sessions_for_job(job_id)
        assert len(sessions) == 2
        assert sessions[-1]["session_id"].endswith("-02")
        assignment = service.worker_view(job_id=job_id)["selected"]["assigned_episode_detail"]
        assert [row["episode_id"] for row in assignment] == ["pri5-workshop:ep-long"]
        assert assignment[0]["attempt_count"] == 1

    # Interrupted session stopped by a provider usage limit: message is clear,
    # resumable state stays intact, and no session is started automatically.
    usage_config = make_config(tmp_path / "usage-limit")
    usage_service = ConsoleService(usage_config)
    usage_job = enqueue_fake_job(
        usage_service, episode_ids=["pri5-workshop:ep-explicit"], batch_size=1
    )
    usage_service.generate_prompt(
        usage_job,
        budget_minutes=45,
        new_session=False,
        confirm=False,
        actor="Operator One",
        role="operator",
    )
    connection = sqlite3.connect(usage_config.state_dir / "queue.sqlite")
    try:
        connection.execute(
            "UPDATE sessions SET status = 'stopped', ended_at = ?, stop_reason = ? WHERE job_id = ? AND status = 'active'",
            ("2026-03-01T12:30:00Z", "SESSION_USAGE_LIMIT", usage_job),
        )
        connection.commit()
    finally:
        connection.close()
    usage_view = usage_service.research_workflow_view(job_id=usage_job)
    assert usage_view["state"] == "continue_research"
    assert any("usage limit" in message["text"].lower() for message in usage_view["messages"])
    assert any("never bypassed" in message["text"].lower() for message in usage_view["messages"])
    assert usage_service.queue_service().queue.active_session(usage_job) is None
    assert len(usage_service.queue_service().queue.sessions_for_job(usage_job)) == 1
    assert usage_service.queue_service().queue.get_job(usage_job)["status"] == "running"


def test_multi_episode_continuation_preserves_completed_work_and_checkpoints(tmp_path):
    clock = Clock()
    config = make_config(tmp_path, clock=clock)
    service = ConsoleService(config)
    job_id = enqueue_fake_job(
        service,
        episode_ids=["pri5-workshop:ep-explicit", "pri5-workshop:ep-unanchored"],
        batch_size=2,
        max_attempts=2,
    )
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get(f"/research?job_id={job_id}").text)
        prepared = post(client, f"/research/{job_id}/prepare", {"budget_minutes": "45"}, csrf=csrf)
        assert prepared.status_code == 200
        assignment = worker_assignment(config, service, job_id)
        emitted = FakeWorkerAdapter(
            behavior={"interrupt_after": 1, "leave_partial": True}
        ).run_session(assignment, state_root=config.state_dir)
        assert emitted["interrupted"] is True
        assert emitted["partial_file_relpath"]
        assert (safe_join(config.state_dir, *emitted["partial_file_relpath"].split("/"))).is_file()
        csrf = csrf_from(client.get(f"/research?job_id={job_id}").text)
        ingest = post(client, f"/research/{job_id}/ingest", {}, csrf=csrf)
        assert ingest.status_code == 200
        assert "accepted 1" in ingest.text.lower()
        rows = service.queue_service().queue.job_episodes(job_id)
        completed = [row["episode_id"] for row in rows if row["status"] == "completed"]
        remaining = [row["episode_id"] for row in rows if row["status"] != "completed"]
        assert len(completed) == 1 and len(remaining) == 1
        assert service.queue_service().queue.get_job(job_id)["status"] == "running"

        # Expire the lease, recover, and verify only unfinished work is reassigned.
        clock.advance(minutes=46)
        expired_page = client.get(f"/research?job_id={job_id}")
        assert 'data-state="continue_research"' in expired_page.text
        csrf = csrf_from(expired_page.text)
        post(client, "/research/recover", {"job_id": job_id}, csrf=csrf)
        after_recover = client.get(f"/research?job_id={job_id}")
        assert f'action="/research/{job_id}/continue"' in after_recover.text
        csrf = csrf_from(after_recover.text)
        continued = post(
            client,
            f"/research/{job_id}/continue",
            {"budget_minutes": "45", "confirm": "yes"},
            csrf=csrf,
        )
        assert continued.status_code == 200
        assert "Worker prompt generated" in continued.text
        second_assignment = worker_assignment(config, service, job_id)
        assigned_ids = [
            str(entry["episode_id"]) for entry in second_assignment["assigned_episodes"]
        ]
        assert assigned_ids == remaining
        assert assigned_ids == ["pri5-workshop:ep-unanchored"]
        assert completed[0] not in assigned_ids
        sessions = service.queue_service().queue.sessions_for_job(job_id)
        assert len(sessions) == 2
        assert sessions[1]["session_id"].endswith("-02")
        row_states = {
            row["episode_id"]: row["status"]
            for row in service.queue_service().queue.job_episodes(job_id)
        }
        assert row_states[completed[0]] == "completed"
        assert row_states[remaining[0]] in {"pending", "running"}
        remaining_rows = {
            row["episode_id"]: row
            for row in service.queue_service().queue.job_episodes(job_id)
        }
        assert remaining_rows[remaining[0]]["attempt_count"] == 1
        # Only the complete proposal was accepted; the partial temp was not ingested.
        assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 1


def test_proposal_polling_is_read_only_and_explicit_ingest_is_idempotent(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"], batch_size=1)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        csrf = csrf_from(client.get(f"/research?job_id={job_id}").text)
        prepared = post(client, f"/research/{job_id}/prepare", {"budget_minutes": "45"}, csrf=csrf)
        assert prepared.status_code == 200
        csrf = csrf_from(prepared.text)
        inbox = _inbox_dir(config, job_id)
        partial = inbox / "partial-proposal.json.tmp"
        partial.write_text('{"partial": true', encoding="utf-8")
        before_actions = len(service.console_store().list_actions(limit=None))
        before_snapshot = _sqlite_snapshot(config)
        before_job = service.queue_service().queue.get_job(job_id)

        poll = client.get(f"/research/poll?job_id={job_id}")
        assert poll.status_code == 200
        payload = poll.json()
        assert payload["read_only"] is True
        assert payload["writes"] == 0
        assert payload["job_id"] == job_id
        assert payload["waiting_for_proposals"] is True
        assert payload["has_unimported_proposals"] is False
        assert payload["json_file_count"] == 0
        assert payload["partial_file_count"] == 1
        assert any(item["name"] == partial.name and item["is_partial"] for item in payload["files"])
        # Repeated polling is read-only: no database bytes, actions, job status, or proposals change.
        for _ in range(3):
            assert client.get(f"/research/poll?job_id={job_id}").json()["writes"] == 0
        assert _sqlite_snapshot(config) == before_snapshot
        assert len(service.console_store().list_actions(limit=None)) == before_actions
        assert service.queue_service().queue.get_job(job_id) == before_job

        assignment = worker_assignment(config, service, job_id)
        emitted = FakeWorkerAdapter().run_session(assignment, state_root=config.state_dir)
        assert emitted["emitted_count"] == 1
        file_name = emitted["emitted"][0]["file_name"]
        after_file_actions = len(service.console_store().list_actions(limit=None))
        after_file_snapshot = _sqlite_snapshot(config)
        payload = client.get(f"/research/poll?job_id={job_id}").json()
        assert payload["read_only"] is True and payload["writes"] == 0
        assert payload["json_file_count"] == 1
        assert payload["pending_file_count"] == 1
        assert payload["has_unimported_proposals"] is True
        assert payload["waiting_for_proposals"] is False
        assert any(item["name"] == file_name and item["is_json"] for item in payload["files"])
        assert _sqlite_snapshot(config) == after_file_snapshot
        assert len(service.console_store().list_actions(limit=None)) == after_file_actions
        # Polling never imports automatically.
        assert service.queue_service().queue.get_job(job_id)["status"] == "running"
        assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0
        assert service.queue_service().queue.accepted_checkpoints(
            source_id="pri5-workshop", episode_id="pri5-workshop:ep-explicit"
        ) == []

        page = client.get(f"/research?job_id={job_id}")
        assert 'data-state="import_results"' in page.text
        assert f'action="/research/{job_id}/ingest"' in page.text
        assert file_name in page.text
        csrf = csrf_from(page.text)
        ingested = post(client, f"/research/{job_id}/ingest", {}, csrf=csrf)
        assert ingested.status_code == 200
        assert "accepted 1" in ingested.text.lower()
        assert "Import summary" in ingested.text
        assert service.queue_service().queue.get_job(job_id)["status"] == "completed"
        observation = sync_and_find_observation(service, "pri5-workshop:ep-explicit")
        assert observation["review_state"] == "pending"
        assert observation["current_decision"] is None
        assert "data-state=\"review_observations\"" in client.get(f"/research?job_id={job_id}").text
        proposal_counts_after_first = service.queue_service().queue.proposal_count(job_id)
        revision_count = len(service.backend().review_queue()["items"])
        csrf = csrf_from(client.get(f"/research?job_id={job_id}").text)
        second = post(client, f"/research/{job_id}/ingest", {}, csrf=csrf)
        assert second.status_code == 200
        assert "accepted 0" in second.text.lower()
        assert service.queue_service().queue.proposal_count(job_id) == proposal_counts_after_first
        assert len(service.backend().review_queue()["items"]) == revision_count
        assert any(
            action["action"] == "worker_proposals_ingested"
            for action in service.console_store().list_actions(limit=None)
        )


def test_editorial_review_readable_cards_expandable_diagnostics_and_actions(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    observation = sync_and_find_observation(service, "pri5-workshop:ep-duplicate-a")
    observation_id = str(observation["observation_id"])
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, REVIEWER_TOKEN)
        listing = client.get("/review")
        assert listing.status_code == 200
        cards = re.findall(
            r'<article class="episode-card" data-testid="observation-card">(.*?)</article>',
            listing.text,
            re.S,
        )
        assert cards
        card = cards[0]
        assert 'data-testid="observation-claim"' in card
        assert "Podcast and episode:" in card
        assert "Scripture references" in card
        assert "Classification" in card
        assert "Grounding" in card
        assert "Evidence locators" in card
        assert "Conflicts" in card
        assert "<details>" in card
        assert "Raw identifiers, and detailed diagnostics" in card or "detailed diagnostics" in card
        assert "Approve…" in card and "Edit…" in card and "Reject…" in card and "Withhold…" in card

        detail = client.get(
            f"/review?observation_id={observation_id}&decision=approved"
        )
        assert detail.status_code == 200
        assert 'data-testid="observation-detail"' in detail.text
        assert 'data-testid="observation-text"' in detail.text
        assert 'data-testid="observation-conflicts"' in detail.text
        assert "Raw identifiers and provenance diagnostics" in detail.text
        assert "Evidence locators" in detail.text
        assert "Conflicts and competing interpretations" in detail.text
        assert "Classification and grounding" in detail.text
        assert "Editorial actions" in detail.text
        assert 'data-decision-shortcut="approved"' in detail.text
        assert 'data-decision-shortcut="edit"' in detail.text
        assert 'data-decision-shortcut="rejected"' in detail.text
        assert 'data-decision-shortcut="withheld"' in detail.text
        assert re.search(r'<option value="approved"\s+selected>', detail.text)
        assert re.search(r'<form[^>]*action="/review/[^"]+/edit"', detail.text)
        assert re.search(r'<form[^>]*action="/review/[^"]+/decision"', detail.text)
        assert "Compare v" in detail.text or "Revision comparison" in detail.text
        assert "data-confirm-submit" in detail.text
        # Raw identifier content is present inside expandable details and edit/decision controls remain intact.
        assert observation_id in detail.text
        assert 'id="edit-reviewer"' in detail.text
        assert 'id="decision-reviewer"' in detail.text
        assert "revision" in detail.text.lower()


def test_smoke_duplicate_prevention_workspace_distinction_and_human_names(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/settings/smoke")
        assert page.status_code == 200
        assert "Synthetic demo workspace" in page.text
        assert "ISOLATED SYNTHETIC DEMO" in page.text
        assert "Human name (operator identity)" in page.text
        assert OPERATOR_TOKEN not in page.text
        assert REVIEWER_TOKEN not in page.text
        for heading in (
            "Prepare synthetic episode",
            "Copy prompt",
            "Run Freebuff manually",
            "Ingest proposal",
            "Verify draft observations",
            "Record manual test outcome",
        ):
            assert heading in page.text
        for step in ("prepare", "prompt", "run", "ingest", "verify", "outcome"):
            assert f'data-testid="smoke-step-{step}"' in page.text

        csrf = csrf_from(page.text)
        no_confirm = post(
            client,
            "/settings/smoke/prepare",
            {"operator_id": "Operator One"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert no_confirm.status_code == 400
        assert error_code_from(no_confirm.text) == "CONFIRMATION_REQUIRED"

        first = post(
            client,
            "/settings/smoke/prepare",
            {"operator_id": "Operator One", "confirm": "yes"},
            csrf=csrf,
        )
        assert first.status_code == 200
        assert "Isolated synthetic Freebuff smoke job prepared" in first.text
        assert "Copy Prompt" in first.text
        assert "Record manual test outcome" in first.text
        assert 'data-testid="smoke-duplicate-warning"' in first.text
        assert 'name="allow_unfinished_duplicate"' in first.text
        unfinished = service.unfinished_synthetic_smoke_job_ids()
        assert len(unfinished) == 1
        first_job_id = unfinished[0]
        job_count = len(service.queue_service().queue.list_jobs())
        assert job_count == 11

        duplicate = post(
            client,
            "/settings/smoke/prepare",
            {"operator_id": "Operator One", "confirm": "yes"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert duplicate.status_code == 400
        assert error_code_from(duplicate.text) == "SMOKE_JOB_UNFINISHED"
        assert len(service.queue_service().queue.list_jobs()) == job_count
        assert service.unfinished_synthetic_smoke_job_ids() == [first_job_id]

        allowed = post(
            client,
            "/settings/smoke/prepare",
            {
                "operator_id": "Operator One",
                "confirm": "yes",
                "allow_unfinished_duplicate": "yes",
            },
            csrf=csrf,
        )
        assert allowed.status_code == 200
        assert len(service.queue_service().queue.list_jobs()) == job_count + 1
        assert len(service.unfinished_synthetic_smoke_job_ids()) == 2

        credential = post(
            client,
            "/settings/smoke/prepare",
            {
                "operator_id": "Operator One",
                "confirm": "yes",
                "api_key": "do-not-store",
            },
            csrf=csrf,
            follow_redirects=False,
        )
        assert credential.status_code == 400
        assert error_code_from(credential.text) == "CONSOLE_CREDENTIAL_FIELD_FORBIDDEN"
        assert "do-not-store" not in credential.text

        note_required = post(
            client,
            "/settings/smoke/outcome",
            {
                "operator_id": "Operator One",
                "status": "completed",
                "confirm": "yes",
                "note": "",
            },
            csrf=csrf,
            follow_redirects=False,
        )
        assert note_required.status_code == 400
        assert error_code_from(note_required.text) == "SMOKE_NOTE_REQUIRED"
        recorded = post(
            client,
            "/settings/smoke/outcome",
            {
                "operator_id": "Operator One",
                "status": "completed",
                "confirm": "yes",
                "note": "Synthetic operator-attested smoke run used fake proposal data only.",
            },
            csrf=csrf,
        )
        assert recorded.status_code == 200
        assert "operator-attested" in recorded.text.lower()
        assert "Console executed attended session" not in recorded.text
        stored = json.loads(
            (config.console_dir / "synthetic-smoke-test.json").read_text(encoding="utf-8")
        )
        assert stored["status"] == "completed"
        assert stored["console_executed_attended_session"] is False
        assert stored["synthetic_only"] is True
        assert stored["recorded_by"] == "Operator One"

    non_demo = make_config(tmp_path / "real", demo=False)
    real_service = ConsoleService(non_demo)
    real_app = create_app(non_demo)
    with TestClient(real_app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        real_page = client.get("/settings/smoke")
        assert real_page.status_code == 200
        assert "Real research workspace" in real_page.text
        assert "not the synthetic demo" in real_page.text
        assert 'action="/settings/smoke/prepare"' not in real_page.text
        csrf = csrf_from(real_page.text)
        blocked = post(
            client,
            "/settings/smoke/prepare",
            {"operator_id": "Operator One", "confirm": "yes"},
            csrf=csrf,
            follow_redirects=False,
        )
        assert blocked.status_code == 400
        assert error_code_from(blocked.text) == "SMOKE_SYNTHETIC_WORKSPACE_REQUIRED"
        assert real_service.queue_service().queue.list_jobs() == []


def test_permissions_csrf_source_read_only_and_credential_privacy(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    observation_id = str(service.backend().review_queue()["items"][0]["observation_id"])
    app = create_app(config)
    with TestClient(app, follow_redirects=False) as anonymous:
        for path in ("/podcasts", "/research", "/publish", "/settings/smoke"):
            response = anonymous.get(path)
            assert response.status_code == 303, path
            assert response.headers["location"].startswith("/login"), path
        poll = anonymous.get("/research/poll?job_id=job-000010")
        assert poll.status_code == 401
        assert poll.json()["code"] == "SESSION_REQUIRED"

    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        for path in ("/podcasts", "/research", "/publish", "/settings/smoke"):
            page = reviewer.get(path)
            assert page.status_code == 200, path
            assert OPERATOR_TOKEN not in page.text
            assert REVIEWER_TOKEN not in page.text
        assert 'data-testid="research-select-form"' not in reviewer.get("/podcasts").text
        assert reviewer.get("/research/poll?job_id=job-000010").json()["read_only"] is True
        assert 'action="/settings/smoke/prepare"' not in reviewer.get("/settings/smoke").text
        csrf = csrf_from(reviewer.get("/settings/smoke").text)
        for url, payload in (
            ("/research/select", {"source_id": "pri5-workshop", "episode_ids": ["pri5-workshop:ep-explicit"]}),
            ("/research/job-000010/prepare", {"budget_minutes": "45"}),
            ("/research/job-000010/ingest", {}),
            ("/settings/smoke/prepare", {"operator_id": "Reviewer One", "confirm": "yes"}),
            ("/settings/smoke/outcome", {"operator_id": "Reviewer One", "confirm": "yes", "status": "in_progress"}),
        ):
            response = reviewer.post(
                url,
                data={"csrf_token": csrf, **payload},
                headers={"Origin": ORIGIN},
            )
            assert response.status_code == 403, url
            assert error_code_from(response.text) == "PERMISSION_DENIED", url

        # Naked Bible stays read-only in the Podcasts experience.
        podcasts = reviewer.get("/podcasts")
        read_only_match = re.search(
            r'<article[^>]*data-testid="readonly-source-card"[^>]*>(.*?)</article>',
            podcasts.text,
            re.S,
        )
        assert read_only_match
        read_only_card = read_only_match.group(1)
        assert "Naked Bible" in podcasts.text
        assert "Read-only compatibility" in read_only_card or "read-only" in read_only_card.lower()
        assert "does not enable acquisition" in read_only_card
        assert "<form" not in read_only_card
        assert "research-select-form" not in read_only_card
        assert "/rights" not in read_only_card and "/publication" not in read_only_card

    with TestClient(app, follow_redirects=False) as operator:
        login(operator, OPERATOR_TOKEN)
        page = operator.get("/")
        assert OPERATOR_TOKEN not in page.text
        csrf = csrf_from(page.text)
        # Cross-origin and missing/invalid CSRF are refused on the guided routes.
        cross = operator.post(
            "/research/select",
            data={"csrf_token": csrf, "source_id": "pri5-workshop", "episode_ids": ["pri5-workshop:ep-explicit"]},
            headers={"Origin": "http://evil.test"},
        )
        assert cross.status_code == 403
        missing = operator.post(
            "/research/select",
            data={"source_id": "pri5-workshop", "episode_ids": ["pri5-workshop:ep-explicit"]},
            headers={"Origin": ORIGIN},
        )
        assert missing.status_code == 403
        wrong = operator.post(
            "/research/select",
            data={"csrf_token": "not-the-token"},
            headers={"Origin": ORIGIN},
        )
        assert wrong.status_code == 403
        # Operator cannot perform reviewer decisions or edits.
        for action in ("decision", "edit"):
            forbidden = operator.post(
                f"/review/{observation_id}/{action}",
                data={
                    "csrf_token": csrf,
                    "reviewer_id": "Operator One",
                    "decision": "approved",
                    "confirm": "yes",
                    "reason": "Synthetic",
                    "observation": "Synthetic changed claim",
                },
                headers={"Origin": ORIGIN},
            )
            assert forbidden.status_code == 403, action
            assert error_code_from(forbidden.text) == "PERMISSION_DENIED", action
        # Guided select route validates authorization inputs server-side.
        before_jobs = len(service.queue_service().queue.list_jobs())
        bad_source = operator.post(
            "/research/select",
            data={
                "csrf_token": csrf,
                "source_id": "not-a-source",
                "episode_ids": ["not-a-source:ep"],
                "adapter": "fake",
                "template_id": "research-extraction-pri5",
                "budget_minutes": "45",
                "batch_size": "1",
            },
            headers={"Origin": ORIGIN},
            follow_redirects=True,
        )
        assert bad_source.status_code == 400
        assert error_code_from(bad_source.text) != ""
        assert len(service.queue_service().queue.list_jobs()) == before_jobs


def test_pri10b_usability_correction_honest_labels_collapsed_details_and_smoke_poll(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as anonymous:
        anonymous.get("/login")
        assert anonymous.get("/settings/smoke/poll?job_id=job-000010").status_code == 401
    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        poll = reviewer.get("/settings/smoke/poll?job_id=job-000010")
        assert poll.status_code == 200
        assert poll.json()["read_only"] is True and poll.json()["writes"] == 0
    with TestClient(app, follow_redirects=True) as operator:
        login(operator, OPERATOR_TOKEN)
        prepared = post(
            operator,
            "/settings/smoke/prepare",
            {"operator_id": "Operator One", "confirm": "yes"},
            csrf=csrf_from(operator.get("/settings/smoke").text),
        )
        job_id = service.unfinished_synthetic_smoke_job_ids()[0]
        assert job_id in prepared.text
        assert 'data-testid="smoke-job-status">Awaiting Freebuff results<' in prepared.text
        assert f'data-poll-url="/settings/smoke/poll?job_id={job_id}"' in prepared.text
        assert 'data-poll-transition="smoke-import"' in prepared.text
        assert 'action="/settings/smoke/' + job_id + '/ingest"' in prepared.text
        assert re.search(r'<button[^>]*data-smoke-import-button[^>]*hidden', prepared.text)
        for testid in (
            "smoke-prompt-details",
            "smoke-session-metadata",
            "smoke-technical-instructions",
        ):
            match = re.search(
                r'<details class="technical-details" data-testid="' + testid + r'"[^>]*>',
                prepared.text,
            )
            assert match and " open" not in match.group(0)
        assert 'id="smoke-prompt-text"' in prepared.text
        assert 'id="smoke-terminal-command"' in prepared.text

        smoke_poll = operator.get(f"/settings/smoke/poll?job_id={job_id}")
        assert smoke_poll.status_code == 200
        smoke_payload = smoke_poll.json()
        assert smoke_payload["read_only"] is True and smoke_payload["writes"] == 0
        assert smoke_payload["json_file_count"] == 0

        assignment = worker_assignment(config, service, job_id)
        emitted = FakeWorkerAdapter().run_session(assignment, state_root=config.state_dir)
        assert emitted["emitted_count"] == 1
        smoke_payload = operator.get(f"/settings/smoke/poll?job_id={job_id}").json()
        assert smoke_payload["json_file_count"] == 1
        assert smoke_payload["has_unimported_proposals"] is True
        assert service.queue_service().queue.proposal_count(job_id).get("accepted", 0) == 0
        with_proposal = operator.get(f"/settings/smoke?job_id={job_id}")
        assert "awaiting freebuff results" in with_proposal.text.lower()
        assert not re.search(
            r'<button[^>]*data-smoke-import-button[^>]*hidden', with_proposal.text
        )

        # Guided Research: honest label, collapsed technical details, live transition hooks.
        research_job = enqueue_fake_job(
            service, episode_ids=["pri5-workshop:ep-explicit"], batch_size=1
        )
        research_text = operator.get(f"/research?job_id={research_job}").text
        research_csrf = csrf_from(research_text)
        prepared_research = post(
            operator,
            f"/research/{research_job}/prepare",
            {"budget_minutes": "45"},
            csrf=research_csrf,
        )
        assert prepared_research.status_code == 200
        run_page = prepared_research.text
        assert 'data-testid="workflow-state" data-state="run_freebuff"' in run_page
        assert 'data-testid="job-status-badge">Awaiting Freebuff results<' in run_page
        assert "Run Freebuff" in run_page  # step label preserved
        assert 'data-testid="current-step-indicator"' in run_page
        assert re.search(r"Step\s*<span data-step-number>3</span>\s*of\s*<span data-step-total>5</span>", run_page)
        assert '<progress class="progress-bar"' in run_page
        assert 'data-poll-transition="research-import"' in run_page
        assert 'data-import-template' in run_page
        for testid in ("prompt-details", "technical-instructions"):
            match = re.search(
                r'<details class="technical-details" data-testid="' + testid + r'"[^>]*>',
                run_page,
            )
            assert match and " open" not in match.group(0)
        assert 'id="research-prompt-text"' in run_page
        assert 'id="terminal-command"' in run_page
        steps_details = re.search(
            r'<details class="workflow-steps-details">([^>]*)>', run_page
        )
        assert steps_details and " open" not in steps_details.group(0)
        assert 'action="/research/' + research_job + '/ingest"' in run_page


    # Worker state labels no longer claim an unverified process is running.
    worker_view = service.worker_view(job_id=research_job)
    assert worker_view["selected"]["worker_state"]["label"].startswith(
        "Awaiting Freebuff results"
    )
    assert "execution unverified" in worker_view["selected"]["worker_state"]["label"]


def test_publication_readiness_safeguards_and_packaging_exclusions(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    publish = service.publish_view(source_id="pri5-workshop", channel="community_beta")
    assert publish["selected_source_id"] == "pri5-workshop"
    keys = [item["key"] for item in publish["checklist"]]
    assert keys == [
        "acquisition_rights",
        "processing_rights",
        "quotation_rights",
        "publication_rights",
        "review_decisions",
        "artifact_generated",
        "verified",
    ]
    missing_keys = {item["key"] for item in publish["missing_items"]}
    assert "publication_rights" in missing_keys
    assert "review_decisions" in missing_keys
    assert publish["rights_href"].startswith("/rights?source_id=pri5-workshop")
    assert publish["publication_href"].startswith("/publication?source_id=pri5-workshop")
    assert publish["git_href"].startswith("/git?source_id=pri5-workshop")

    app = create_app(config)
    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        page = client_page = reviewer.get("/publish?source_id=pri5-workshop&channel=community_beta")
        assert client_page.status_code == 200
        assert "Not ready yet" in client_page.text
        assert 'data-testid="publish-checklist"' in client_page.text
        assert 'data-testid="publish-missing"' in client_page.text
        assert 'data-testid="publish-artifact-preview"' in client_page.text
        assert 'data-testid="publish-git-actions"' in client_page.text
        assert 'action="/git/' not in client_page.text
        assert "/git?source_id=pri5-workshop" in client_page.text
        legacy_publication = reviewer.get(
            "/publication?source_id=pri5-workshop&channel=community_beta"
        )
        assert legacy_publication.status_code == 200
        assert "blocked" in legacy_publication.text.lower()
        git_page = reviewer.get("/git?source_id=pri5-workshop&channel=community_beta")
        assert git_page.status_code == 200
        for action in ("branch", "commit", "push", "pr"):
            assert f'action="/git/{action}"' not in git_page.text

    output_dir = config.state_dir / "blocked-publication-output"
    with pytest.raises(ConsoleActionError) as blocked:
        service.generate_publication_from_form(
            "pri5-workshop",
            {
                "channel": "community_beta",
                "output_dir": str(output_dir),
                "reviewer_id": "Reviewer One",
                "confirm": "yes",
            },
            actor="Reviewer One",
            role="reviewer",
        )
    assert blocked.value.code == "PUBLICATION_NOT_ELIGIBLE"
    assert not output_dir.exists()

    # New PRI10B templates/static assets inherit the existing private package exclusions.
    def ignore_lines(name: str) -> list[str]:
        return [
            line.strip()
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

    def excluded(entries: list[str], path: str) -> bool:
        normalized = path.strip("/")
        for entry in entries:
            pattern = entry.rstrip("/")
            if pattern.startswith("/"):
                pattern = pattern[1:]
            if pattern.endswith("/**"):
                prefix = pattern[:-3].rstrip("/")
                if normalized == prefix or normalized.startswith(prefix + "/"):
                    return True
            elif pattern.endswith("*"):
                if normalized.startswith(pattern[:-1]):
                    return True
            elif normalized == pattern or normalized.startswith(pattern + "/"):
                return True
        return False

    vercel = ignore_lines(".vercelignore")
    docker = ignore_lines(".dockerignore")
    new_private_files = (
        "tools/research_console/app.py",
        "tools/research_console/service.py",
        "tools/research_console/templates/podcasts.html",
        "tools/research_console/templates/research.html",
        "tools/research_console/templates/publish.html",
        "tools/research_console/templates/smoke.html",
        "tools/research_console/templates/settings.html",
        "tools/research_console/static/console.js",
        "tools/research_console/static/console.css",
        "docs/podcast-ingestion-pri10b-report.md",
        "tests/test_podcast_research_pri10b.py",
        "tests/playwright/test_research_console_pri10b.py",
    )
    for entries, label in ((vercel, ".vercelignore"), (docker, ".dockerignore")):
        for path in new_private_files:
            assert excluded(entries, path) is True, (label, path)
        for required in ("bhf_web/app.py", "framework/commentary/service.py"):
            assert excluded(entries, required) is False, (label, required)
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "tools/research_console" not in pyproject
    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    for forbidden in (
        "tools/research_console",
        "podcasts.html",
        "research.html",
        "publish.html",
        "smoke.html",
        "console.js",
    ):
        assert forbidden not in manifest
    vercel_config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_config["functions"]["bhf_web/app.py"]["excludeFiles"] == "{.bhf-data/**,build/**}"
