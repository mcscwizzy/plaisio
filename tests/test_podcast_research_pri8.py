"""PRI8 tests for Research Console security, authorized Git workflow,
Freebuff operational hardening, backup/recovery, and deployment boundaries.

All tests use synthetic fixtures, isolated repositories, and fake executables.
No real GitHub publication action, no real podcast material, and no production
state are touched.
"""

from __future__ import annotations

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

import tools.research_console.backups as backups_module
from tools.research_console.app import create_app
from tools.research_console.backups import BackupError, BackupService
from tools.research_console.config import ConsoleConfig
from tools.research_console.demo import build_demo_workspace
from tools.research_console.git_workflow import (
    DEFAULT_BRANCH_PREFIX,
    GitWorkflowError,
    PUBLIC_ARTIFACT_ROOT,
    validate_branch_name,
    validate_message,
    validate_public_artifact_path,
)
from tools.research_console.security import (
    MAX_REQUEST_BYTES,
    ROLE_PERMISSIONS,
    ConsoleSecurityError,
    redact_mapping,
    redact_text,
    resolve_within_root,
    safe_filename,
    safe_relative_path,
)
from tools.research_console.service import ConsoleActionError, ConsoleService
from tests.test_podcast_research_pri5 import (
    build_proposal_for_assignment,
    finalize_proposal,
    inbox_dir,
    load_assignment,
    write_json,
)
from tests.test_podcast_research_pri7 import (
    OPERATOR_TOKEN,
    ORIGIN,
    REVIEWER_TOKEN,
    approve_observation,
    csrf_from,
    enqueue_fake_job,
    error_code_from,
    login,
    make_config,
    post,
    prepare_publishable_workspace,
)

ROOT = Path(__file__).resolve().parents[1]
REAL_GIT = shutil.which("git")
assert REAL_GIT, "git must be available for isolated test repositories"


# ---------------------------------------------------------------------------
# Isolated repository and fake tool helpers


def _run_git(args: list[str], cwd: Path, *, env: dict[str, str] | None = None) -> str:
    completed = subprocess.run(
        [str(REAL_GIT), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return completed.stdout.strip()


def _write_fake_tool(path: Path, log_path: Path, *, kind: str) -> None:
    if kind == "git":
        body = f"""#!{sys.executable}
import json, os, sys
with open({str(log_path)!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(["git", *sys.argv[1:]]) + "\\n")
fail = os.environ.get("BHF_FAKE_GIT_FAIL", "")
if fail and any(fail in item for item in sys.argv[1:]):
    print("simulated git failure", file=sys.stderr)
    sys.exit(1)
os.execv({REAL_GIT!r}, [{REAL_GIT!r}, *sys.argv[1:]])
"""
    else:
        body = f"""#!{sys.executable}
import json, os, sys
with open({str(log_path)!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(["gh", *sys.argv[1:]]) + "\\n")
if os.environ.get("BHF_FAKE_GH_FAIL", ""):
    print("simulated gh failure", file=sys.stderr)
    sys.exit(1)
print("https://github.com/example/plaisio/pull/143")
"""
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def make_git_env(tmp_path: Path) -> dict[str, Any]:
    repo = tmp_path / "isolated-repo"
    repo.mkdir()
    env = {
        "GIT_AUTHOR_NAME": "Research Console Test",
        "GIT_AUTHOR_EMAIL": "console-test@example.invalid",
        "GIT_COMMITTER_NAME": "Research Console Test",
        "GIT_COMMITTER_EMAIL": "console-test@example.invalid",
    }
    _run_git(["init", "-q", "-b", "main"], repo)
    _run_git(["config", "user.name", "Research Console Test"], repo)
    _run_git(["config", "user.email", "console-test@example.invalid"], repo)
    base = repo / PUBLIC_ARTIFACT_ROOT
    base.mkdir(parents=True)
    (base / ".gitkeep").write_text("", encoding="utf-8")
    _run_git(["add", "--", PUBLIC_ARTIFACT_ROOT + "/.gitkeep"], repo, env=env)
    _run_git(["commit", "-q", "-m", "Initial isolated fixture repository"], repo, env=env)
    origin = tmp_path / "origin.git"
    _run_git(["init", "--bare", "-q", str(origin)], tmp_path)
    _run_git(["remote", "add", "origin", str(origin)], repo)
    log = tmp_path / "tool-calls.jsonl"
    fake_git = tmp_path / "fake-git"
    fake_gh = tmp_path / "fake-gh"
    _write_fake_tool(fake_git, log, kind="git")
    _write_fake_tool(fake_gh, log, kind="gh")
    return {
        "repo": repo,
        "origin": origin,
        "log": log,
        "git": fake_git,
        "gh": fake_gh,
        "env": env,
    }


def _prepare_git_workspace(tmp_path: Path, git_env: dict[str, Any]) -> tuple[ConsoleConfig, ConsoleService, Path, str]:
    config, service, _job_id, observation_id = prepare_publishable_workspace(tmp_path)
    config.git_repo_root = git_env["repo"].resolve()
    config.git_binary = str(git_env["git"])
    config.gh_binary = str(git_env["gh"])
    output_dir = config.publication_dir / "pri5-workshop"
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
    return config, service, output_dir, observation_id


def _git_forms(output_dir: Path, branch: str = "") -> dict[str, Any]:
    form: dict[str, Any] = {
        "source_id": "pri5-workshop",
        "channel": "community_beta",
        "output_dir": str(output_dir),
    }
    if branch:
        form["branch_name"] = branch
    return form


def _tool_calls(log_path: Path) -> list[list[str]]:
    if not log_path.is_file():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# 1. Security hardening


def test_request_guard_host_dns_rebinding_body_limit_and_headers(tmp_path):
    config = make_config(tmp_path)
    app = create_app(config)

    # DNS rebinding / foreign Host headers are refused before routing.
    for bad_host in ("evil.example", "127.0.0.1.evil.example", "127.0.0.1:9999", "localhost@evil.example"):
        with TestClient(app, base_url=f"http://{bad_host}") as client:
            response = client.get("/healthz")
        assert response.status_code == 421, bad_host
        assert response.json()["code"] == "HOST_INVALID"
        assert response.headers.get("X-Content-Type-Options") == "nosniff"
        assert response.headers.get("Cache-Control") == "no-store, private, max-age=0"

    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        # Local-only bind and hardened security headers.
        assert config.host == "127.0.0.1"
        assert health.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "usb=()" in health.headers["Permissions-Policy"]
        assert health.headers["Cache-Control"] == "no-store, private, max-age=0"
        assert health.headers["Pragma"] == "no-cache"
        assert "object-src 'none'" in health.headers["Content-Security-Policy"]
        assert health.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert health.headers["Cross-Origin-Resource-Policy"] == "same-origin"

        # Oversized bodies are rejected by Content-Length and by streamed bytes.
        too_big = client.post(
            "/login",
            content=b"x" * (MAX_REQUEST_BYTES + 1),
            headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": "http://testserver"},
        )
        assert too_big.status_code == 413
        assert too_big.json()["code"] == "REQUEST_TOO_LARGE"
        # A foreign Origin still fails same-origin checks on login POST.
        foreign = client.post(
            "/login",
            data={"token": OPERATOR_TOKEN, "next": "/"},
            headers={"Origin": "http://evil.example"},
        )
        assert foreign.status_code == 403
        assert error_code_from(foreign.text) == "ORIGIN_INVALID"


def test_session_permissions_csrf_origin_and_operator_reviewer_boundaries(tmp_path):
    config = make_config(tmp_path)
    app = create_app(config)
    assert "git" in ROLE_PERMISSIONS["operator"]
    assert "git" not in ROLE_PERMISSIONS["reviewer"]
    assert set(ROLE_PERMISSIONS["operator"]).isdisjoint({"review", "rights", "publication"})

    with TestClient(app, follow_redirects=False) as anonymous:
        response = anonymous.get("/git")
        assert response.status_code in {302, 303}
        assert "/login" in response.headers.get("location", "")
        missing = anonymous.post("/git/branch", data={}, headers={"Origin": ORIGIN})
        assert missing.status_code == 401
        assert error_code_from(missing.text) == "SESSION_REQUIRED"

    with TestClient(app, follow_redirects=True) as operator:
        login(operator, OPERATOR_TOKEN)
        csrf = csrf_from(operator.get("/settings").text)
        # Missing Origin/Referer is rejected.
        no_origin = operator.post(
            "/queue/recover",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )
        assert no_origin.status_code == 403
        assert error_code_from(no_origin.text) == "ORIGIN_INVALID"
        # Wrong CSRF token is rejected.
        bad_csrf = operator.post(
            "/queue/recover",
            data={"csrf_token": "wrong"},
            headers={"Origin": ORIGIN},
            follow_redirects=False,
        )
        assert bad_csrf.status_code == 403
        assert error_code_from(bad_csrf.text) == "CSRF_TOKEN_INVALID"
        # Credential-like form fields are refused and never stored.
        credential_form = operator.post(
            "/queue/recover",
            data={"csrf_token": csrf, "api_key": "sk-not-a-real-key-000000000000"},
            headers={"Origin": ORIGIN},
            follow_redirects=False,
        )
        assert credential_form.status_code == 400
        assert error_code_from(credential_form.text) == "CONSOLE_CREDENTIAL_FIELD_FORBIDDEN"
        # Operator cannot perform human editorial review decisions.
        review_page = operator.get("/review")
        review_csrf = csrf_from(review_page.text)
        review_post = operator.post(
            "/review/pri5-pri5-workshop-ep-duplicate-a-c0-explicit-1/decision",
            data={"csrf_token": review_csrf, "reviewer_id": "Operator One", "decision": "approved", "confirm": "yes"},
            headers={"Origin": ORIGIN},
            follow_redirects=False,
        )
        assert review_post.status_code == 403
        assert error_code_from(review_post.text) == "PERMISSION_DENIED"

    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        git_page = reviewer.get("/git")
        assert git_page.status_code == 200
        assert "Read-only session" in git_page.text
        csrf = csrf_from(git_page.text)
        branch_post = post(
            reviewer,
            "/git/branch",
            {
                "source_id": "pri5-workshop",
                "channel": "community_beta",
                "operator_id": "Reviewer One",
                "confirm": "yes",
            },
            csrf=csrf,
            follow_redirects=False,
        )
        assert branch_post.status_code == 403
        assert error_code_from(branch_post.text) == "PERMISSION_DENIED"


def test_path_filename_symlink_demo_reset_and_untrusted_html_safety(tmp_path):
    for unsafe in ("../secret", "/etc/passwd", "a/../b", "a\\b", "a//b", "a/\x00b", "~/x"):
        with pytest.raises(ConsoleSecurityError) as exc:
            safe_relative_path(unsafe)
        assert exc.value.code in {"PATH_INVALID", "PATH_UNSAFE"}
    for unsafe_name in ("../evil.json", "a/b.json", "bad<name>.json", ".hidden", "", "name\x00.json"):
        with pytest.raises(ConsoleSecurityError) as exc:
            safe_filename(unsafe_name)
        assert exc.value.code == "FILENAME_UNSAFE"

    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("outside", encoding="utf-8")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ConsoleSecurityError) as exc:
        resolve_within_root(root, "escape", "secret.txt")
    assert exc.value.code == "PATH_UNSAFE"

    # Publication output cannot escape private state or traverse symlinks.
    config = make_config(tmp_path / "workspace")
    service = ConsoleService(config)
    link = config.state_dir / "linked-output"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ConsoleActionError) as symlink_exc:
        service.generate_publication_from_form(
            "pri5-workshop",
            {"channel": "community_beta", "output_dir": str(link), "reviewer_id": "Reviewer One", "confirm": "yes"},
            actor="Reviewer One",
            role="reviewer",
        )
    assert symlink_exc.value.code == "PUBLICATION_OUTPUT_UNSAFE"

    # Demo reset never overwrites non-demo private state, even explicitly.
    fresh = ConsoleConfig.build(
        root=ROOT,
        state_dir=tmp_path / "fresh" / "state",
        operator_token=OPERATOR_TOKEN,
        reviewer_token=REVIEWER_TOKEN,
    )
    marker_file = fresh.state_dir / "prompts" / "non-demo.txt"
    marker_file.parent.mkdir(parents=True, exist_ok=True)
    marker_file.write_text("keep private non-demo prompt", encoding="utf-8")
    with pytest.raises(Exception) as reset_exc:
        build_demo_workspace(fresh, rebuild=True)
    assert getattr(reset_exc.value, "code", None) == "DEMO_STATE_NOT_EMPTY"
    assert marker_file.read_text(encoding="utf-8") == "keep private non-demo prompt"
    assert not fresh.demo_marker_path.exists()

    # Even a forged demo marker cannot reset state that tracks non-demo sources.
    demo_config = make_config(tmp_path / "demo")
    tracked = json.loads(demo_config.tracked_registry_path.read_text(encoding="utf-8"))
    demo_config.registry_path.write_text(json.dumps(tracked, indent=2) + "\n", encoding="utf-8")
    before_registry = demo_config.registry_path.read_bytes()
    with pytest.raises(Exception) as forged_exc:
        build_demo_workspace(demo_config, rebuild=True)
    assert getattr(forged_exc.value, "code", None) == "DEMO_STATE_NOT_EMPTY"
    assert demo_config.registry_path.read_bytes() == before_registry

    # Untrusted registry text is escaped in rendered HTML.
    html_config = make_config(tmp_path / "html")
    registry = json.loads(html_config.registry_path.read_text(encoding="utf-8"))
    for source in registry["sources"]:
        if source["source_id"] == "pri5-workshop":
            source["podcast"]["name"] = '<script>alert("console-xss")</script>'
    html_config.registry_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    app = create_app(html_config)
    with TestClient(app, follow_redirects=True) as client:
        login(client, OPERATOR_TOKEN)
        page = client.get("/git?source_id=pri5-workshop")
    assert page.status_code == 200
    assert '<script>alert("console-xss")</script>' not in page.text
    assert "&lt;script&gt;alert(&#34;console-xss&#34;)&lt;/script&gt;" in page.text or "&lt;script&gt;" in page.text


def test_audit_log_redaction_credentials_and_worker_proposal_authorization(tmp_path):
    assert "ghp_" not in redact_text("token ghp_abcdefghijklmnopqrstuvwxyz0123456789")
    cleaned = redact_mapping(
        {
            "password": "hunter2",
            "transcript_text": "PRIVATE TRANSCRIPT",
            "nested": {"api_key": "sk-aaaaaaaaaaaaaaaaaaaaaaaa", "note": "Authorization: Bearer abcdefghijklmnop"},
        }
    )
    assert cleaned["password"] == "[redacted]"
    assert cleaned["transcript_text"] == "[redacted]"
    assert cleaned["nested"]["api_key"] == "[redacted]"
    assert "abcdefghijklmnop" not in json.dumps(cleaned)

    config = make_config(tmp_path)
    service = ConsoleService(config)
    store = service.console_store()
    raw_secret = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    store.record_action(
        actor=f"operator {raw_secret}",
        role="operator",
        action="redaction_probe",
        target_type="test",
        target_id="probe",
        details={
            "password": "hunter2",
            "api_key": "sk-aaaaaaaaaaaaaaaaaaaaaaaa",
            "transcript_text": "PRIVATE TRANSCRIPT CONTENT",
            "note": "Authorization: Bearer abcdefghijklmnop",
            "safe": "kept",
        },
    )
    row = next(item for item in store.list_actions() if item["action"] == "redaction_probe")
    details = row.get("details") or {}
    assert details["password"] == "[redacted]"
    assert details["api_key"] == "[redacted]"
    assert details["transcript_text"] == "[redacted]"
    assert details["safe"] == "kept"
    serialized = json.dumps(row)
    for forbidden in ("hunter2", "PRIVATE TRANSCRIPT CONTENT", "abcdefghijklmnop", raw_secret):
        assert forbidden not in serialized
    db_bytes = (config.state_dir / "console.sqlite").read_bytes()
    for forbidden in (b"hunter2", b"PRIVATE TRANSCRIPT CONTENT", raw_secret.encode("utf-8")):
        assert forbidden not in db_bytes

    # A worker proposal that tries to authorize review, rights, or publication is quarantined.
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-conflict"])
    queue = service.queue_service()
    prompt = queue.next_prompt(job_id, budget_minutes=45)
    proposal = build_proposal_for_assignment(load_assignment(prompt))
    proposal["review_decision"] = "approved"
    proposal["rights_decision"] = {"publication": "granted"}
    proposal["observations"][0]["review_status"] = "reviewed"
    proposal["observations"][0]["publication_eligibility"] = "eligible"
    proposal["observations"][0]["rights_override"] = {"publication": "granted"}
    finalize_proposal(proposal)
    write_json(inbox_dir(queue, job_id) / "authorization-attempt.json", proposal)
    rejected = service.ingest_job(job_id, actor="Operator One", role="operator")
    assert rejected["accepted_count"] == 0
    assert rejected["quarantined_count"] == 1
    reason_codes = {reason["code"] for reason in rejected["quarantined"][0]["reasons"]}
    assert "PROPOSAL_AUTHORIZATION_FORBIDDEN" in reason_codes


# ---------------------------------------------------------------------------
# 2. Authorized Git publication workflow


def test_authorized_git_preview_validation_and_eligibility_refusals(tmp_path):
    git_env = make_git_env(tmp_path)
    config, service, output_dir, observation_id = _prepare_git_workspace(tmp_path, git_env)
    git = service.git_service()
    preview = git.preview("pri5-workshop", channel="community_beta")
    artifact_path = f"{PUBLIC_ARTIFACT_ROOT}/pri5-workshop/pri5-workshop.public.json"
    manifest_path = f"{PUBLIC_ARTIFACT_ROOT}/pri5-workshop/pri5-workshop.manifest.json"
    assert preview["changed"] is True
    assert [entry["path"] for entry in preview["files"]] == [artifact_path, manifest_path]
    assert all(entry["status"] == "added" for entry in preview["files"])
    assert all(entry["kind"] in {"artifact", "manifest"} for entry in preview["files"])
    assert artifact_path in preview["diff"] and manifest_path in preview["diff"]
    assert preview["branch_name"].startswith(DEFAULT_BRANCH_PREFIX)
    assert preview["pr"]["base"] == "preview"
    assert preview["pr"]["draft"] is True
    assert preview["pr"]["merge_allowed"] is False
    assert set(preview["protected_branches"]) == {"master", "preview", "main"}
    assert preview["tooling"]["shell"] is False
    assert preview["tooling"]["credentials_stored"] is False
    assert preview["artifact"]["sha256"] == hashlib.sha256(
        (output_dir / "pri5-workshop.public.json").read_bytes()
    ).hexdigest()
    candidates = git.candidate_artifacts()
    candidate = next(item for item in candidates if item["source_id"] == "pri5-workshop")
    assert candidate["verified"] is True
    assert candidate["artifact_sha256"] == preview["artifact"]["sha256"]

    # Tampered artifact bytes are rejected before any worktree exists.
    artifact_file = output_dir / "pri5-workshop.public.json"
    original_bytes = artifact_file.read_bytes()
    artifact_file.write_bytes(original_bytes + b" ")
    with pytest.raises(GitWorkflowError) as tampered:
        git.preview("pri5-workshop", channel="community_beta")
    assert tampered.value.code == "GIT_ARTIFACT_UNVERIFIED"
    assert not (config.state_dir / "git-worktrees").exists()
    artifact_file.write_bytes(original_bytes)

    # A stale artifact after a new human review revision is rejected.
    service.edit_observation_from_form(
        observation_id,
        {
            "reviewer_id": "Reviewer One",
            "reason": "PRI8 stale artifact check",
            "observation": service.backend().inspect_observation(observation_id)["observation"]["observation"]
            + " (PRI8 revision)",
        },
        actor="Reviewer One",
        role="reviewer",
    )
    approve_observation(service, observation_id)
    with pytest.raises(GitWorkflowError) as stale:
        git.preview("pri5-workshop", channel="community_beta")
    assert stale.value.code in {"GIT_ARTIFACT_UNVERIFIED", "GIT_ARTIFACT_STALE"}

    # Revoking publication rights blocks Git publication as ineligible.
    service.revoke_rights_from_form(
        "pri5-workshop",
        episode_id="",
        form={
            "dimension": "publication",
            "revocation_reason": "PRI8 rights revoked",
            "revocation_evidence_ref": "pri8-revocation-evidence",
            "reviewer_id": "Reviewer One",
            "confirm": "yes",
        },
        actor="Reviewer One",
        role="reviewer",
    )
    with pytest.raises(GitWorkflowError) as revoked:
        git.preview("pri5-workshop", channel="community_beta")
    assert revoked.value.code == "GIT_ARTIFACT_NOT_ELIGIBLE"


def test_authorized_git_branch_commit_push_draft_pr_and_history_with_fake_tools(tmp_path):
    git_env = make_git_env(tmp_path)
    config, service, output_dir, _observation_id = _prepare_git_workspace(tmp_path, git_env)
    git = service.git_service()
    preview = git.preview("pri5-workshop", channel="community_beta")
    branch = preview["branch_name"]
    marker = tmp_path / "shell-injection-marker"
    marker2 = tmp_path / "shell-injection-pr-marker"

    # Each action requires explicit confirmation and a named operator identity.
    with pytest.raises(GitWorkflowError) as no_confirm:
        git.create_branch(_git_forms(output_dir, branch) | {"operator_id": "Operator One"}, actor="Operator One", role="operator")
    assert no_confirm.value.code == "CONFIRMATION_REQUIRED"
    with pytest.raises(GitWorkflowError) as no_operator:
        git.create_branch(_git_forms(output_dir, branch) | {"confirm": "yes"}, actor="local-operator", role="operator")
    assert no_operator.value.code == "OPERATOR_ID_REQUIRED"

    created = git.create_branch(
        _git_forms(output_dir, branch) | {"operator_id": "Operator One", "confirm": "yes"},
        actor="Operator One",
        role="operator",
    )
    assert created["branch"] == branch
    worktree = config.state_dir / "git-worktrees" / branch.replace("/", "-")
    assert worktree.is_dir()
    assert (worktree / ".git").exists()

    # Push and PR cannot happen before the separate commit/push confirmations.
    with pytest.raises(GitWorkflowError) as push_early:
        git.push(
            _git_forms(output_dir, branch) | {"operator_id": "Operator One", "confirm": "yes"},
            actor="Operator One",
            role="operator",
        )
    assert push_early.value.code == "GIT_COMMIT_REQUIRED"
    with pytest.raises(GitWorkflowError) as pr_early:
        git.open_draft_pr(
            _git_forms(output_dir, branch)
            | {"operator_id": "Operator One", "confirm": "yes", "pr_title": "Draft title", "pr_body": "Body"},
            actor="Operator One",
            role="operator",
        )
    assert pr_early.value.code == "GIT_PUSH_REQUIRED"

    commit_message = f'Add verified publication artifact "$(touch {marker})"'
    committed = git.commit(
        _git_forms(output_dir, branch)
        | {"operator_id": "Operator One", "confirm": "yes", "commit_message": commit_message},
        actor="Operator One",
        role="operator",
    )
    assert committed["commit_sha"]
    assert set(committed["files"]) == {entry["path"] for entry in preview["files"]}
    assert not marker.exists(), "commit message must never be interpreted by a shell"
    committed_files = _run_git(["show", "--pretty=", "--name-only", "HEAD"], worktree).splitlines()
    assert sorted(committed_files) == sorted(entry["path"] for entry in preview["files"])
    for forbidden in ("session_tokens.json", "session_secret.txt", ".sqlite", "transcript", "demo-workspace"):
        assert all(forbidden not in item for item in committed_files)

    with pytest.raises(GitWorkflowError) as push_no_confirm:
        git.push(
            _git_forms(output_dir, branch) | {"operator_id": "Operator One"},
            actor="Operator One",
            role="operator",
        )
    assert push_no_confirm.value.code == "CONFIRMATION_REQUIRED"
    pushed = git.push(
        _git_forms(output_dir, branch) | {"operator_id": "Operator One", "confirm": "yes"},
        actor="Operator One",
        role="operator",
    )
    assert pushed["remote"] == "origin"
    remote_sha = _run_git(["--git-dir", str(git_env["origin"]), "rev-parse", f"refs/heads/{branch}"], tmp_path)
    assert remote_sha == committed["commit_sha"]

    # Wrong PR base is refused; protected branches cannot be PR bases.
    with pytest.raises(GitWorkflowError) as wrong_base:
        git.open_draft_pr(
            _git_forms(output_dir, branch)
            | {
                "operator_id": "Operator One",
                "confirm": "yes",
                "base": "master",
                "pr_title": "Draft title",
                "pr_body": "Draft body",
            },
            actor="Operator One",
            role="operator",
        )
    assert wrong_base.value.code == "GIT_PR_BASE_NOT_ALLOWED"

    pr_title = f'Add verified publication artifact "$(touch {marker2})"'
    opened = git.open_draft_pr(
        _git_forms(output_dir, branch)
        | {"operator_id": "Operator One", "confirm": "yes", "pr_title": pr_title, "pr_body": "Synthetic draft body"},
        actor="Operator One",
        role="operator",
    )
    assert opened["pr_url"] == "https://github.com/example/plaisio/pull/143"
    assert opened["base"] == "preview"
    assert opened["draft"] is True
    assert opened["merge_allowed"] is False
    assert not marker2.exists(), "PR title must never be interpreted by a shell"

    calls = _tool_calls(git_env["log"])
    gh_calls = [call for call in calls if call[0] == "gh"]
    assert len(gh_calls) == 1
    gh_args = gh_calls[0][1:]
    assert gh_args[:3] == ["pr", "create", "--base"]
    assert "preview" in gh_args and "--draft" in gh_args and "--head" in gh_args
    assert branch in gh_args
    assert pr_title in gh_args
    git_calls = [call for call in calls if call[0] == "git"]
    assert any("worktree" in call and "add" in call for call in calls if call[0] == "git")
    commit_call = next(call for call in git_calls if "commit" in call and "-m" in call)
    assert commit_message in commit_call
    assert any("push" in call and branch in call for call in git_calls)
    assert any("diff" in call and "--cached" in call and "--check" in call for call in git_calls)
    assert not hasattr(git, "merge")

    view = git.view(source_id="pri5-workshop", channel="community_beta")
    assert view["pr_url"] == "https://github.com/example/plaisio/pull/143"
    successful = [item["action"] for item in view["operations"] if item["outcome"] == "ok"]
    for expected in ("git_branch_created", "git_commit_created", "git_branch_pushed", "git_pr_opened"):
        assert expected in successful
    rejected = [item for item in view["operations"] if item["outcome"] == "rejected"]
    assert rejected
    assert all(item["error_code"] for item in rejected)
    assert view["preview"]["changed"] is True  # main checkout is untouched; branch worktree holds the commit


def test_git_workflow_blocks_disallowed_files_diff_check_and_unsafe_paths(tmp_path, monkeypatch):
    for protected in ("master", "preview", "main", "origin/master", "research-console/master"):
        with pytest.raises(GitWorkflowError) as exc:
            validate_branch_name(protected)
        assert exc.value.code in {"GIT_PROTECTED_BRANCH", "GIT_BRANCH_INVALID"}
    with pytest.raises(GitWorkflowError) as prefix_exc:
        validate_branch_name("feature/not-a-publication-branch")
    assert prefix_exc.value.code == "GIT_BRANCH_PREFIX_REQUIRED"
    for bad_branch in ("research-console/publication-a;rm -rf /", "research-console/publication-..", "research-console/publication-a b"):
        with pytest.raises(GitWorkflowError) as bad_branch_exc:
            validate_branch_name(bad_branch)
        assert bad_branch_exc.value.code == "GIT_BRANCH_INVALID"
    for bad_path in (
        "bhf_web/data/podcast-publication/../secret.public.json",
        "bhf_web/data/podcast-publication/pri5-workshop/evil.json",
        "tools/research_console/state/console/registry.json",
        "bhf_web/data/podcast-publication/pri5-workshop/private.public.json",
        ".bhf-data/podcast-research/pri5-workshop.public.json",
        "bhf_web/data/podcast-publication/pri5-workshop/a.sqlite",
    ):
        with pytest.raises((GitWorkflowError, ConsoleSecurityError)):
            validate_public_artifact_path(bad_path)
    with pytest.raises(GitWorkflowError) as title_exc:
        validate_message("line one\nline two", field="Pull request title", required=True, limit=200)
    assert title_exc.value.code == "GIT_MESSAGE_INVALID"
    with pytest.raises(GitWorkflowError) as control_exc:
        validate_message("bad\x01title", field="Commit message", required=True, limit=240)
    assert control_exc.value.code == "GIT_MESSAGE_INVALID"

    git_env = make_git_env(tmp_path)
    config, service, output_dir, _observation_id = _prepare_git_workspace(tmp_path, git_env)
    git = service.git_service()
    preview = git.preview("pri5-workshop", channel="community_beta")
    branch = preview["branch_name"]
    git.create_branch(
        _git_forms(output_dir, branch) | {"operator_id": "Operator One", "confirm": "yes"},
        actor="Operator One",
        role="operator",
    )
    worktree = config.state_dir / "git-worktrees" / branch.replace("/", "-")

    # An unexpected untracked/private file in the worktree blocks commit.
    (worktree / "private-transcript.txt").write_text("private", encoding="utf-8")
    with pytest.raises(GitWorkflowError) as disallowed:
        git.commit(
            _git_forms(output_dir, branch)
            | {"operator_id": "Operator One", "confirm": "yes", "commit_message": "Add verified artifact"},
            actor="Operator One",
            role="operator",
        )
    assert disallowed.value.code == "GIT_DISALLOWED_FILES"
    (worktree / "private-transcript.txt").unlink()

    # git diff --cached --check failure blocks commit.
    monkeypatch.setenv("BHF_FAKE_GIT_FAIL", "--check")
    with pytest.raises(GitWorkflowError) as diff_failed:
        git.commit(
            _git_forms(output_dir, branch)
            | {"operator_id": "Operator One", "confirm": "yes", "commit_message": "Add verified artifact"},
            actor="Operator One",
            role="operator",
        )
    assert diff_failed.value.code == "GIT_DIFF_CHECK_FAILED"
    monkeypatch.delenv("BHF_FAKE_GIT_FAIL", raising=False)

    # A symlinked target public artifact is refused during preview.
    target_dir = git_env["repo"] / PUBLIC_ARTIFACT_ROOT / "pri5-workshop"
    target_dir.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-artifact.json"
    outside.write_text("{}", encoding="utf-8")
    (target_dir / "pri5-workshop.public.json").symlink_to(outside)
    with pytest.raises(GitWorkflowError) as symlink_exc:
        git.preview("pri5-workshop", channel="community_beta")
    assert symlink_exc.value.code == "GIT_SYMLINK_UNSAFE"


def test_git_http_routes_operator_only_and_confirmations(tmp_path):
    git_env = make_git_env(tmp_path)
    config, service, output_dir, _observation_id = _prepare_git_workspace(tmp_path, git_env)
    preview = service.git_service().preview("pri5-workshop", channel="community_beta")
    branch = preview["branch_name"]
    app = create_app(config)

    with TestClient(app, follow_redirects=True) as operator:
        login(operator, OPERATOR_TOKEN)
        page = operator.get("/git?source_id=pri5-workshop&channel=community_beta")
        assert page.status_code == 200
        assert "Git Publication" in page.text
        assert 'data-testid="git-verified-preview"' in page.text
        assert 'data-testid="git-diff"' in page.text
        assert PUBLIC_ARTIFACT_ROOT in page.text
        assert "merge allowed: no" in page.text.lower()
        csrf = csrf_from(page.text)
        base_form = {
            "source_id": "pri5-workshop",
            "channel": "community_beta",
            "output_dir": str(output_dir),
            "branch_name": branch,
            "operator_id": "Operator One",
        }
        no_confirm = post(operator, "/git/branch", base_form, csrf=csrf, follow_redirects=False)
        assert no_confirm.status_code == 400
        assert error_code_from(no_confirm.text) == "CONFIRMATION_REQUIRED"
        created = post(operator, "/git/branch", base_form | {"confirm": "yes"}, csrf=csrf)
        assert created.status_code == 200
        assert "Dedicated publication branch and worktree created" in created.text
        committed = post(
            operator,
            "/git/commit",
            base_form | {"confirm": "yes", "commit_message": "Add verified publication artifact"},
            csrf=csrf,
        )
        assert committed.status_code == 200
        assert "Publication commit created" in committed.text
        pushed = post(operator, "/git/push", base_form | {"confirm": "yes"}, csrf=csrf)
        assert pushed.status_code == 200
        assert "Publication feature branch pushed" in pushed.text
        opened = post(
            operator,
            "/git/pr",
            base_form
            | {
                "confirm": "yes",
                "base": "preview",
                "pr_title": "Add verified publication artifact",
                "pr_body": "Synthetic PR body",
            },
            csrf=csrf,
        )
        assert opened.status_code == 200
        assert 'data-testid="git-pr-url"' in opened.text
        assert "https://github.com/example/plaisio/pull/143" in opened.text
        assert 'data-testid="git-operations"' in opened.text
        assert "Operator One" in opened.text

    with TestClient(app, follow_redirects=True) as reviewer:
        login(reviewer, REVIEWER_TOKEN)
        page = reviewer.get("/git?source_id=pri5-workshop&channel=community_beta")
        csrf = csrf_from(page.text)
        denied = post(
            reviewer,
            "/git/branch",
            {
                "source_id": "pri5-workshop",
                "channel": "community_beta",
                "output_dir": str(output_dir),
                "branch_name": branch,
                "operator_id": "Reviewer One",
                "confirm": "yes",
            },
            csrf=csrf,
            follow_redirects=False,
        )
        assert denied.status_code == 403
        assert error_code_from(denied.text) == "PERMISSION_DENIED"


# ---------------------------------------------------------------------------
# 3. Freebuff operational hardening


def test_worker_operational_states_recovery_log_and_synthetic_smoke(tmp_path):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    view = service.worker_view(job_id="job-000003")
    selected = view["selected"]
    assert selected["execution_verified"] is False
    assert selected["worker_state"]["execution_verified"] is False
    assert selected["worker_state"]["state"] in {"active_unverified", "expired"}
    assert selected["recovery"]["steps"]
    assert view["smoke"]["status"] == "outstanding"
    assert view["smoke"]["attended_execution_outstanding"] is True
    assert view["smoke"].get("console_executed_attended_session") is None

    now = "2026-03-01T12:00:00Z"
    classify = ConsoleService._classify_session
    active = classify({"status": "active", "lease_expires_at": "2026-03-01T13:00:00Z"}, now=now)
    assert active["operational_state"] == "active_unverified"
    assert active["execution_verified"] is False
    expired = classify({"status": "active", "lease_expires_at": "2026-03-01T11:00:00Z"}, now=now)
    assert expired["operational_state"] == "expired"
    assert expired["lease_expired"] is True
    completed = classify({"status": "stopped", "stop_reason": "completed"}, now=now)
    assert completed["operational_state"] == "completed"
    paused = classify({"status": "stopped", "stop_reason": "SESSION_USAGE_LIMIT"}, now=now)
    assert paused["operational_state"] == "paused_limit"
    interrupted = classify({"status": "stopped", "stop_reason": "replaced_by_next_prompt"}, now=now)
    assert interrupted["operational_state"] == "interrupted"
    job_without_session = ConsoleService._classify_job_worker_state(
        {"status": "running"}, None, now=now
    )
    assert job_without_session["state"] == "unverified"
    assert job_without_session["execution_verified"] is False
    labels = {
        item.get("label") or item.get("operational_label")
        for item in (active, expired, completed, paused, interrupted, job_without_session)
    }
    assert len(labels) == 6

    # Synthetic Freebuff smoke workflow: prepare in marked demo workspace only.
    job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-explicit"])
    service.generate_prompt(job_id, budget_minutes=45, new_session=False, confirm=False, actor="Operator One", role="operator")
    log_path = config.state_dir / "logs" / "worker-sessions.jsonl"
    assert log_path.is_file()
    log_text = log_path.read_text(encoding="utf-8")
    events = [json.loads(line) for line in log_text.splitlines() if line.strip()]
    assert any(entry["event"] == "prompt_generated" for entry in events)
    prompt_text = service.worker_view(job_id=job_id)["selected"]["prompt_text"]
    assert prompt_text
    assert prompt_text[:80] not in log_text
    assert "transcript" not in log_text.lower() or "transcripts" not in log_text.lower()

    with pytest.raises(ConsoleActionError) as smoke_no_confirm:
        service.prepare_synthetic_smoke_from_form({"operator_id": "Operator One"}, actor="Operator One", role="operator")
    assert smoke_no_confirm.value.code == "CONFIRMATION_REQUIRED"
    smoke = service.prepare_synthetic_smoke_from_form(
        {"operator_id": "Operator One", "confirm": "yes"},
        actor="Operator One",
        role="operator",
    )
    smoke_job_id = smoke["job_id"]
    smoke_job = service.queue_service().queue.get_job(smoke_job_id)
    assert smoke_job["worker_adapter"] == "freebuff-interactive"
    assert smoke_job["session_budget_minutes"] == 45
    assert service.worker_view(job_id=smoke_job_id)["selected"]["prompt_text"]
    with pytest.raises(ConsoleActionError) as completed_note:
        service.record_smoke_outcome_from_form(
            {"operator_id": "Operator One", "confirm": "yes", "status": "completed", "note": ""},
            actor="Operator One",
            role="operator",
        )
    assert completed_note.value.code == "SMOKE_NOTE_REQUIRED"
    recorded = service.record_smoke_outcome_from_form(
        {
            "operator_id": "Operator One",
            "confirm": "yes",
            "status": "completed",
            "note": "Manual operator-attended synthetic smoke run completed.",
        },
        actor="Operator One",
        role="operator",
    )
    assert recorded["status"] == "completed"
    stored = json.loads((config.console_dir / "synthetic-smoke-test.json").read_text(encoding="utf-8"))
    assert stored["console_executed_attended_session"] is False
    assert stored["synthetic_only"] is True

    # Smoke preparation is refused outside the marked synthetic demo workspace.
    non_demo = ConsoleConfig.build(
        root=ROOT,
        state_dir=tmp_path / "non-demo" / "state",
        operator_token=OPERATOR_TOKEN,
        reviewer_token=REVIEWER_TOKEN,
        registry_path=tmp_path / "non-demo" / "registry.json",
    )
    non_demo_service = ConsoleService(non_demo)
    with pytest.raises(ConsoleActionError) as non_demo_exc:
        non_demo_service.prepare_synthetic_smoke_from_form(
            {"operator_id": "Operator One", "confirm": "yes"},
            actor="Operator One",
            role="operator",
        )
    assert non_demo_exc.value.code == "SMOKE_SYNTHETIC_WORKSPACE_REQUIRED"

    # Worker page renders operational sections and honest state labels.
    app = create_app(config)
    with TestClient(app, follow_redirects=True) as operator:
        login(operator, OPERATOR_TOKEN)
        page = operator.get("/worker?job_id=job-000003")
    assert page.status_code == 200
    for testid in (
        'data-testid="worker-operational"',
        'data-testid="worker-state-badge"',
        'data-testid="worker-recovery"',
        'data-testid="worker-session-log"',
        'data-testid="worker-smoke"',
    ):
        assert testid in page.text
    assert "execution verified: no" in page.text.lower()
    assert "does not prove" in page.text.lower() or "cannot see or confirm" in page.text.lower()
    assert "freebuff" in page.text.lower()


# ---------------------------------------------------------------------------
# 4. Backup and recovery


def test_backup_active_operations_dry_run_corrupt_and_interrupted_restore_rollback(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    service = ConsoleService(config)
    backup_service = service.backup_service()

    # Active operations state exists (running jobs/sessions). Add transcript
    # cache and verify it is excluded by default.
    normalized = config.state_dir / "normalized" / "pri5-workshop" / "ep-explicit.json"
    normalized.parent.mkdir(parents=True, exist_ok=True)
    normalized.write_text('{"synthetic": "transcript cache"}\n', encoding="utf-8")
    active_job = service.queue_view()["jobs"][0]
    assert active_job is not None
    backup = backup_service.create_backup(created_by="Operator One")
    backup_id = backup["backup_id"]
    manifest = json.loads((config.backup_dir / backup_id / "manifest.json").read_text(encoding="utf-8"))
    paths = {entry["path"] for entry in manifest["files"]}
    assert "state/queue.sqlite" in paths
    assert "state/review.sqlite" in paths
    assert "state/console.sqlite" in paths
    assert any(path.startswith("state/prompts/") for path in paths)
    assert any(path.startswith("state/checkpoints/") for path in paths) or any(
        path.startswith("state/inbox/") or path.startswith("state/proposals/") for path in paths
    )
    assert "state/console/registry.json" in paths
    assert not any("normalized/" in path for path in paths)
    assert not any(path.endswith(("session_tokens.json", "session_secret.txt")) for path in paths)
    verification = BackupService(config).verify_backup(backup_id)
    assert verification["valid"] is True
    assert verification["checksum_verified"] is True

    # Dry-run validates checksums and makes no writes and no pre-restore backup.
    queue_before = (config.state_dir / "queue.sqlite").read_bytes()
    backups_before = {item["backup_id"] for item in BackupService(config).list_backups()}
    dry = service.restore_backup_from_form(backup_id, {"dry_run": "yes"}, actor="Operator One", role="operator")
    assert dry["dry_run"] is True
    assert dry["restored"] is False
    assert dry["checksum_verified"] is True
    assert (config.state_dir / "queue.sqlite").read_bytes() == queue_before
    assert {item["backup_id"] for item in BackupService(config).list_backups()} == backups_before

    # Corrupted backup is rejected before any state is touched.
    copy_dir = config.backup_dir / "backup-corrupt-pri8"
    shutil.copytree(config.backup_dir / backup_id, copy_dir)
    manifest_path = copy_dir / "manifest.json"
    manifest_copy = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_copy["backup_id"] = "backup-corrupt-pri8"
    manifest_path.write_text(json.dumps(manifest_copy, indent=2) + "\n", encoding="utf-8")
    target = next(path for path in (copy_dir / "files").rglob("*.json") if path.name != "manifest.json")
    target.write_text("corrupted backup content", encoding="utf-8")
    corrupt_check = BackupService(config).verify_backup("backup-corrupt-pri8")
    assert corrupt_check["valid"] is False
    assert corrupt_check["checksum_verified"] is False
    with pytest.raises(BackupError) as corrupt_restore:
        BackupService(config).restore_backup("backup-corrupt-pri8", confirm=True, restored_by="Operator One")
    assert corrupt_restore.value.code == "BACKUP_CHECKSUM_INVALID"
    assert (config.state_dir / "queue.sqlite").read_bytes() == queue_before

    # Change live state after the baseline backup, then interrupt restore partway.
    extra_job_id = enqueue_fake_job(service, episode_ids=["pri5-workshop:ep-inferred"])
    modified_job_ids = {item["job_id"] for item in service.queue_view()["jobs"]}
    assert extra_job_id in modified_job_ids
    assert len(modified_job_ids) > 10
    original_replace = backups_module._replace_path
    calls = {"count": 0}

    def interrupted_replace(source: Any, destination: Any) -> None:
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("simulated restart during restore")
        original_replace(source, destination)

    monkeypatch.setattr(backups_module, "_replace_path", interrupted_replace)
    with pytest.raises(BackupError) as interrupted:
        BackupService(config).restore_backup(backup_id, confirm=True, restored_by="Operator One")
    monkeypatch.setattr(backups_module, "_replace_path", original_replace)
    assert interrupted.value.code == "BACKUP_RESTORE_INTERRUPTED"
    assert interrupted.value.details.get("rolled_back") is True
    assert calls["count"] >= 3
    # Rollback restored the pre-restore state, not the older baseline.
    after_job_ids = {item["job_id"] for item in service.queue_view()["jobs"]}
    assert after_job_ids == modified_job_ids
    pre_restore_id = interrupted.value.details.get("pre_restore_backup_id")
    assert pre_restore_id
    assert BackupService(config).verify_backup(pre_restore_id)["valid"] is True
    # Audit entries for dry-run attempt and restore refusal/rollback are present.
    actions = {item["action"] for item in service.console_store().list_actions()}
    assert "backup_restore_dry_run" in actions


# ---------------------------------------------------------------------------
# 5. Deployment boundaries


def test_deployment_boundaries_exclude_console_private_state_wheels_and_docker():
    try:
        import tomllib
    except ImportError:  # pragma: no cover
        import tomli as tomllib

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
    for entries, label in ((vercel, ".vercelignore"), (docker, ".dockerignore")):
        for sensitive in (
            "tools/research_console/server.py",
            "tools/research_console/templates/worker.html",
            "tools/research_console/static/console.css",
            ".bhf-data/podcast-research/queue.sqlite",
            ".bhf-data/podcast-research/console/session_tokens.json",
            ".bhf-data/podcast-research/backups/backup-1/manifest.json",
            ".bhf-data/podcast-research/normalized/pri5-workshop/ep-explicit.json",
        ):
            assert excluded(entries, sensitive) is True, (label, sensitive)
        # Required public runtime/CKP resources remain included.
        for required in (
            "bhf_web/app.py",
            "framework/commentary/service.py",
            "framework/canonical_library/objects/books/genesis.json",
            "framework/lexical/database/lexicon.sqlite.gz",
            "bhf_web/data/naked_bible_public.json",
        ):
            assert excluded(entries, required) is False, (label, required)

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["uvicorn", "bhf_web.app:app", "--host", "0.0.0.0", "--port", "8080"]' in dockerfile
    assert "research_console" not in dockerfile
    assert "requirements-gui" not in dockerfile
    assert "COPY . ." in dockerfile

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    packages = project["tool"]["setuptools"]["packages"]["find"]["include"]
    assert all("tools" not in pattern and "research_console" not in pattern for pattern in packages)
    assert all("tools" not in name for name in project["project"]["scripts"])
    dependencies = " ".join(project["project"]["dependencies"]).lower()
    assert "selenium" not in dependencies and "playwright" not in dependencies
    assert "requests" not in dependencies
    optional = project["project"]["optional-dependencies"]
    assert "requirements-gui.txt" in (ROOT / ".vercelignore").read_text(encoding="utf-8")
    assert "requirements-gui.txt" in (ROOT / ".dockerignore").read_text(encoding="utf-8")
    # Console uses only the existing framework/stdlib stack; no ingestion-only or GUI dependency was added.
    assert set(optional) >= {"dev", "gui", "webkit"}

    manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
    for forbidden in ("tools/research_console", ".bhf-data", "podcast-publication", "podcast-research", "session_tokens", "transcripts"):
        assert forbidden not in manifest
    vercel_config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert vercel_config["functions"]["bhf_web/app.py"]["excludeFiles"] == "{.bhf-data/**,build/**}"
    vercelignore_text = (ROOT / ".vercelignore").read_text(encoding="utf-8")
    assert "tools/research_console/**" in vercelignore_text
    assert ".bhf-data/podcast-research/**" in vercelignore_text
