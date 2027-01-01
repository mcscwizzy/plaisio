"""FastAPI application for the private, local-only PLAISIO Research Console.

Routes are thin adapters around ConsoleService. Local sessions use signed
HttpOnly cookies, every state-changing request requires same-origin Origin or
Referer plus a per-session CSRF token, and worker versus reviewer action groups
are enforced server-side. No console route is mounted in the public PLAISIO app.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.datastructures import FormData, ImmutableMultiDict
from starlette.exceptions import HTTPException as StarletteHTTPException

from framework.research.podcasts.eligibility import EligibilityError
from framework.research.podcasts.prompts import PromptTemplateError
from framework.research.podcasts.publication import PublicationError
from framework.research.podcasts.queue import QueueError
from framework.research.podcasts.review import ReviewError
from framework.research.podcasts.rights import RightsError
from framework.research.podcasts.security import SecurityError as PodcastSecurityError

from .adapters import AdapterConfigError
from .backups import BackupError
from .config import ConsoleConfig, ConsoleConfigError
from .git_workflow import GitWorkflowError
from .security import (
    ConsoleRequestGuardMiddleware,
    ConsoleSecurityError,
    MAX_REQUEST_BYTES,
    ROLE_LABELS,
    ROLE_PERMISSIONS,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    allowed_host_names,
    build_session,
    identify_role,
    reject_credential_fields,
    require_csrf,
    require_permission,
    require_same_origin,
    session_has_permission,
    verify_session,
)
from .service import ConsoleActionError, ConsoleService

TOOLS_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = TOOLS_DIR / "templates"
STATIC_DIR = TOOLS_DIR / "static"

NAV_ITEMS = [
    {"key": "dashboard", "label": "Dashboard", "href": "/"},
    {"key": "podcasts", "label": "Podcasts", "href": "/podcasts"},
    {"key": "research", "label": "Research", "href": "/research"},
    {"key": "review", "label": "Review", "href": "/review"},
    {"key": "publish", "label": "Publish", "href": "/publish"},
    {"key": "settings", "label": "Settings", "href": "/settings"},
]

ADVANCED_NAV_ITEMS = [
    {"key": "registry", "label": "Podcast Registry", "href": "/registry", "section": "podcasts"},
    {"key": "episodes", "label": "Episodes (advanced)", "href": "/episodes", "section": "podcasts"},
    {"key": "queue", "label": "Job Queue (advanced)", "href": "/queue", "section": "research"},
    {"key": "worker", "label": "Worker Manager (advanced)", "href": "/worker", "section": "research"},
    {"key": "quality", "label": "Research Quality", "href": "/quality", "section": "settings"},
    {"key": "rights", "label": "Rights Management", "href": "/rights", "section": "publish"},
    {"key": "publication", "label": "Publication output", "href": "/publication", "section": "publish"},
    {"key": "git", "label": "Git Publication", "href": "/git", "section": "publish"},
    {"key": "prompts", "label": "Prompt Manager", "href": "/prompts", "section": "settings"},
    {"key": "smoke", "label": "Synthetic Smoke Test", "href": "/settings/smoke", "section": "settings"},
]

NOTICES = {
    "signed_in": "Signed in to the private local console session.",
    "signed_out": "Signed out of the private local console session.",
    "job_created": "Research batch created. Prepare the research prompt in Research when ready.",
    "job_pause": "Job pause action completed.",
    "job_resume": "Job resumed to pending.",
    "job_retry": "Retry action completed for eligible episodes.",
    "job_cancel": "Job cancelled.",
    "queue_recovered": "Expired worker leases were recovered.",
    "prompt_generated": "Worker prompt generated. Copy it to the operator-attended session.",
    "proposals_ingested": "Proposal inbox ingestion finished.",
    "observation_saved": "Observation revision saved.",
    "decision_recorded": "Editorial decision recorded as a human decision.",
    "batch_review_complete": "Batch review processed selected observations.",
    "rights_recorded": "Rights decision recorded.",
    "rights_revoked": "Rights decision revoked; history is preserved.",
    "published": "Publication generation completed in the private output directory.",
    "verified": "Publication verification ran.",
    "rolled_back": "Publication rollback completed from the latest backup.",
    "version_created": "New inactive prompt template version saved.",
    "template_activated": "Prompt template version activated for future jobs.",
    "template_rolled_back": "Prompt template rolled back for future jobs.",
    "settings_saved": "Console worker settings saved.",
    "backup_created": "Consistent private state backup created.",
    "backup_verified": "Backup checksum verification ran.",
    "backup_restored": "Private state restored from the verified backup; a pre-restore backup was created.",
    "source_updated": "Private draft source configuration updated.",
    "git_branch_created": "Dedicated publication branch and worktree created.",
    "git_committed": "Publication commit created after explicit confirmation.",
    "git_pushed": "Publication feature branch pushed to origin (protected branches never pushed).",
    "git_pr_opened": "Draft pull request opened targeting preview.",
    "backup_restore_dry_run": "Restore dry-run validated checksums and made no writes.",
    "synthetic_smoke_prepared": "Isolated synthetic Freebuff smoke job prepared. Copy the prompt and run Freebuff manually.",
    "synthetic_smoke_recorded": "Synthetic smoke-test status recorded as operator-attested metadata.",
    "research_recovered": "Expired worker leases were recovered. Unfinished episodes are resumable.",
    "smoke_duplicate_blocked": "An unfinished synthetic smoke job already exists.",
}

MULTI_FORM_KEYS = {"observation_ids", "episode_ids"}

FRAMEWORK_ERRORS = (
    QueueError,
    ReviewError,
    RightsError,
    EligibilityError,
    PublicationError,
    PromptTemplateError,
    AdapterConfigError,
    BackupError,
    ConsoleActionError,
    ConsoleConfigError,
    GitWorkflowError,
    PodcastSecurityError,
)

env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _pretty_json(value: Any, limit: int = 22000) -> str:
    import json

    text = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True, default=str)
    if len(text) > limit:
        return text[:limit] + "\n… truncated for display …"
    return text


def _bytes_human(value: Any) -> str:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GB"


def _short_sha(value: Any, length: int = 12) -> str:
    text = str(value or "")
    return text[:length] if text else "—"


env.filters["pretty_json"] = _pretty_json
env.filters["bytes_human"] = _bytes_human
env.filters["short_sha"] = _short_sha


def _sanitize_next(value: Any) -> str:
    text = str(value or "/").strip()
    if not text.startswith("/") or text.startswith("//") or "\r" in text or "\n" in text:
        return "/"
    parsed = urlsplit(text)
    if parsed.scheme or parsed.netloc:
        return "/"
    return text


def _form_mapping(form: FormData | ImmutableMultiDict[str, Any] | Mapping[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if hasattr(form, "getlist") and hasattr(form, "keys"):
        for key in form.keys():
            values = form.getlist(key)
            if key in MULTI_FORM_KEYS or len(values) > 1:
                data[key] = values
            else:
                data[key] = values[0] if values else ""
    else:
        data.update(dict(form.items()))
    return data


def _error_payload(exc: BaseException) -> tuple[str, str, int, dict[str, Any]]:
    if hasattr(exc, "as_dict") and callable(getattr(exc, "as_dict")):
        payload = exc.as_dict()
        code = str(payload.get("code") or getattr(exc, "code", "ACTION_FAILED"))
        message = str(payload.get("message") or getattr(exc, "message", str(exc)))
        details = dict(payload.get("details") or {})
        status = int(getattr(exc, "status_code", 400))
        return code, message, status, details
    code = str(getattr(exc, "code", "ACTION_FAILED"))
    message = str(getattr(exc, "message", str(exc)))
    details = dict(getattr(exc, "details", {}) or {})
    status = int(getattr(exc, "status_code", 400))
    return code, message, status, details


def create_app(config: ConsoleConfig) -> FastAPI:
    app = FastAPI(
        title="PLAISIO Research Console",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config
    app.state.service = ConsoleService(config)
    app.state.allowed_hosts = sorted(allowed_host_names(config))
    app.add_middleware(
        ConsoleRequestGuardMiddleware,
        allowed_hosts=set(app.state.allowed_hosts),
        expected_port=config.port,
        max_body_bytes=MAX_REQUEST_BYTES,
    )
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="console-static")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; "
            "object-src 'none'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'",
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        if request.url.path != "/static" and not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store, private, max-age=0")
            response.headers.setdefault("Pragma", "no-cache")
        return response

    def get_session(request: Request) -> dict[str, Any] | None:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        return verify_session(config.session_secret, token)

    def notice_text(request: Request) -> str:
        key = str(request.query_params.get("notice") or "").strip()
        base = NOTICES.get(key)
        if not base:
            return ""
        extras: list[str] = []
        for param, label in (
            ("count", "Recovered jobs"),
            ("accepted", "Accepted"),
            ("duplicates", "Duplicates"),
            ("quarantined", "Quarantined"),
            ("rejected", "Rejected"),
            ("errors", "Errors"),
            ("approved", "Approved"),
            ("blocked", "Blocked"),
        ):
            raw = request.query_params.get(param)
            if raw is not None and str(raw).strip() != "":
                try:
                    extras.append(f"{label}: {int(raw)}")
                except ValueError:
                    pass
        backup_id = request.query_params.get("backup_id")
        if backup_id:
            extras.append(f"Backup: {backup_id}")
        pre_restore = request.query_params.get("pre_restore")
        if pre_restore:
            extras.append(f"Pre-restore backup: {pre_restore}")
        return base + (f" ({'; '.join(extras)})" if extras else "")

    def render(
        request: Request,
        template_name: str,
        context: Mapping[str, Any] | None = None,
        *,
        status_code: int = 200,
        session: dict[str, Any] | None = None,
        active_page: str = "",
        error_detail: Mapping[str, Any] | None = None,
    ) -> HTMLResponse:
        active_session = session if session is not None else get_session(request)
        merged: dict[str, Any] = {
            "config": config,
            "session": active_session,
            "role_label": ROLE_LABELS.get(str(active_session.get("role")), "") if active_session else "",
            "permissions": list(active_session.get("permissions") or []) if active_session else [],
            "csrf_token": active_session.get("csrf") if active_session else "",
            "nav_items": NAV_ITEMS,
            "advanced_nav_items": ADVANCED_NAV_ITEMS,
            "active_page": active_page,
            "demo_marker": config.demo_marker(),
            "is_demo": config.is_demo_workspace,
            "notice_text": notice_text(request),
            "error_detail": dict(error_detail) if error_detail else None,
            "current_path": request.url.path,
            "can": lambda permission: session_has_permission(active_session, permission),
        }
        if context:
            merged.update(context)
        template = env.get_template(template_name)
        html = template.render(**merged)
        return HTMLResponse(html, status_code=status_code)

    def require_page_session(request: Request, permission: str = "view") -> dict[str, Any] | RedirectResponse:
        session = get_session(request)
        if session is None:
            target = _sanitize_next(str(request.url.path) + (f"?{request.url.query}" if request.url.query else ""))
            return RedirectResponse(url=f"/login?next={quote(target, safe='/')}", status_code=303)
        if not session_has_permission(session, permission):
            raise ConsoleSecurityError(
                "PERMISSION_DENIED",
                "This local session does not have permission to view this page.",
                403,
                required_permission=permission,
            )
        return session

    async def guard_post(request: Request, permission: str) -> tuple[dict[str, Any], dict[str, Any]]:
        session = get_session(request)
        if session is None:
            raise ConsoleSecurityError(
                "SESSION_REQUIRED",
                "Sign in with a local console token before changing state.",
                401,
            )
        require_same_origin(request)
        require_permission(session, permission)
        form = await request.form()
        require_csrf(session, str(form.get("csrf_token") or ""))
        mapping = _form_mapping(form)
        reject_credential_fields(mapping)
        return session, mapping

    def actor_for(session: dict[str, Any], form: Mapping[str, Any] | None = None, *, prefer_reviewer: bool = False) -> str:
        if prefer_reviewer and form:
            reviewer = str(form.get("reviewer_id") or "").strip()
            if reviewer:
                return reviewer
        return "local-operator" if session.get("role") == "operator" else "local-reviewer"

    def error_response(
        request: Request,
        exc: BaseException,
        *,
        status_code: int | None = None,
        session: dict[str, Any] | None = None,
    ) -> HTMLResponse:
        code, message, default_status, details = _error_payload(exc)
        status = status_code or default_status
        active_session = session if session is not None else get_session(request)
        return render(
            request,
            "error.html",
            {
                "error_code": code,
                "error_message": message,
                "error_details": details,
                "error_json": _pretty_json(details) if details else "",
            },
            status_code=status,
            session=active_session,
            active_page="",
            error_detail={"code": code, "message": message, "details": details},
        )

    @app.exception_handler(ConsoleSecurityError)
    async def handle_security_error(request: Request, exc: ConsoleSecurityError):
        return error_response(request, exc)

    @app.exception_handler(ConsoleActionError)
    async def handle_action_error(request: Request, exc: ConsoleActionError):
        return error_response(request, exc)

    @app.exception_handler(QueueError)
    @app.exception_handler(ReviewError)
    @app.exception_handler(RightsError)
    @app.exception_handler(EligibilityError)
    @app.exception_handler(PublicationError)
    @app.exception_handler(PromptTemplateError)
    @app.exception_handler(AdapterConfigError)
    @app.exception_handler(BackupError)
    @app.exception_handler(ConsoleConfigError)
    @app.exception_handler(GitWorkflowError)
    @app.exception_handler(PodcastSecurityError)
    async def handle_framework_error(request: Request, exc: Exception):
        return error_response(request, exc)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException):
        return error_response(
            request,
            ConsoleActionError(
                "HTTP_NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR",
                str(exc.detail or "Request failed."),
                status_code=exc.status_code,
            ),
        )

    # ------------------------------------------------------------------
    # Health and authentication

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "app": "plaisio-research-console",
                "local_only_default": config.host == "127.0.0.1",
                "synthetic_demo": config.is_demo_workspace,
            }
        )

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        existing = get_session(request)
        if existing is not None:
            return RedirectResponse(url=_sanitize_next(request.query_params.get("next")), status_code=303)
        return render(
            request,
            "login.html",
            {
                "next_path": _sanitize_next(request.query_params.get("next")),
                "login_error": None,
                "token_file": str(Path(config.console_dir) / "session_tokens.json"),
            },
            session=None,
            active_page="login",
        )

    @app.post("/login", response_class=HTMLResponse)
    async def login_submit(request: Request):
        require_same_origin(request)
        form = await request.form()
        token = str(form.get("token") or "")
        next_path = _sanitize_next(form.get("next"))
        role = identify_role(token, operator_token=config.operator_token, reviewer_token=config.reviewer_token)
        if role is None:
            return render(
                request,
                "login.html",
                {
                    "next_path": next_path,
                    "login_error": "Invalid local console token. Use the operator or reviewer token printed by the local server start command.",
                    "token_file": str(Path(config.console_dir) / "session_tokens.json"),
                },
                status_code=401,
                session=None,
                active_page="login",
            )
        cookie_value, payload = build_session(config.session_secret, role=role)
        try:
            app.state.service.console_store().record_action(
                actor=f"local-{role}",
                role=role,
                action="session_signed_in",
                target_type="local_session",
                target_id=role,
                details={"permissions": payload["permissions"]},
            )
        except Exception:
            pass
        response = RedirectResponse(url=next_path, status_code=303)
        response.set_cookie(
            SESSION_COOKIE_NAME,
            cookie_value,
            max_age=SESSION_MAX_AGE_SECONDS,
            httponly=True,
            samesite="strict",
            path="/",
            secure=False,
        )
        return response

    @app.post("/logout", response_class=HTMLResponse)
    async def logout(request: Request):
        session, _form = await guard_post(request, "view")
        try:
            app.state.service.console_store().record_action(
                actor=f"local-{session.get('role')}",
                role=str(session.get("role")),
                action="session_signed_out",
                target_type="local_session",
                target_id=str(session.get("role")),
                details={},
            )
        except Exception:
            pass
        response = RedirectResponse(url="/login?notice=signed_out", status_code=303)
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return response

    # ------------------------------------------------------------------
    # Primary pages (GET)

    @app.get("/", response_class=HTMLResponse)
    async def overview_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        return render(
            request,
            "overview.html",
            {
                "overview": app.state.service.overview(),
                "workflow": app.state.service.research_workflow_view(),
            },
            session=session,
            active_page="dashboard",
        )

    @app.get("/podcasts", response_class=HTMLResponse)
    async def podcasts_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.podcasts_view(
            query=str(request.query_params.get("q") or ""),
            source_id=str(request.query_params.get("source_id") or ""),
        )
        return render(request, "podcasts.html", {"view": view}, session=session, active_page="podcasts")

    @app.get("/research", response_class=HTMLResponse)
    async def research_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        ingest_summary = None
        if request.query_params.get("notice") == "proposals_ingested":
            ingest_summary = {
                key: int(request.query_params.get(key) or 0)
                for key in ("accepted", "duplicates", "quarantined", "rejected", "errors")
            }
            ingest_summary["files_seen"] = sum(
                ingest_summary[key] for key in ("accepted", "duplicates", "quarantined", "rejected")
            )
        view = app.state.service.research_workflow_view(
            job_id=str(request.query_params.get("job_id") or ""),
            ingest_summary=ingest_summary,
        )
        return render(request, "research.html", {"view": view}, session=session, active_page="research")

    @app.get("/research/poll")
    async def research_poll(request: Request):
        session = get_session(request)
        if session is None:
            return JSONResponse({"code": "SESSION_REQUIRED", "message": "Sign in to poll proposal files."}, status_code=401)
        if not session_has_permission(session, "view"):
            return JSONResponse({"code": "PERMISSION_DENIED", "message": "This session cannot view this job."}, status_code=403)
        job_id = str(request.query_params.get("job_id") or "").strip()
        if not job_id:
            return JSONResponse({"code": "QUEUE_JOB_UNKNOWN", "message": "A job_id is required."}, status_code=400)
        try:
            payload = app.state.service.poll_proposals(job_id)
        except ConsoleActionError as exc:
            return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)
        return JSONResponse(payload)

    @app.get("/publish", response_class=HTMLResponse)
    async def publish_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.publish_view(
            source_id=str(request.query_params.get("source_id") or ""),
            channel=str(request.query_params.get("channel") or ""),
        )
        return render(request, "publish.html", {"view": view}, session=session, active_page="publish")

    @app.get("/registry", response_class=HTMLResponse)
    async def registry_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        discover_id = str(request.query_params.get("discover") or "").strip()
        discovery = app.state.service.local_discovery(discover_id) if discover_id else None
        return render(
            request,
            "registry.html",
            {"registry_view": app.state.service.registry_overview(), "discovery": discovery},
            session=session,
            active_page="podcasts",
        )

    @app.get("/episodes", response_class=HTMLResponse)
    async def episodes_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.episodes_view(
            query=str(request.query_params.get("q") or ""),
            source_id=str(request.query_params.get("source_id") or ""),
            normalization_status=str(request.query_params.get("normalization") or ""),
            job_status=str(request.query_params.get("job_status") or ""),
            review_filter=str(request.query_params.get("review") or ""),
            inspect_episode_id=str(request.query_params.get("inspect") or ""),
        )
        return render(request, "episodes.html", {"view": view}, session=session, active_page="podcasts")

    @app.get("/queue", response_class=HTMLResponse)
    async def queue_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.queue_view(
            job_id=str(request.query_params.get("job_id") or ""),
            status=str(request.query_params.get("status") or ""),
        )
        return render(request, "queue.html", {"view": view}, session=session, active_page="research")

    @app.get("/worker", response_class=HTMLResponse)
    async def worker_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        ingest_summary = None
        if request.query_params.get("notice") == "proposals_ingested":
            ingest_summary = {
                key: int(request.query_params.get(key) or 0)
                for key in ("accepted", "duplicates", "quarantined", "rejected", "errors")
            }
            ingest_summary["files_seen"] = sum(
                ingest_summary[key] for key in ("accepted", "duplicates", "quarantined", "rejected")
            )
        view = app.state.service.worker_view(
            job_id=str(request.query_params.get("job_id") or ""),
            session_id=str(request.query_params.get("session") or ""),
            ingest_summary=ingest_summary,
        )
        return render(request, "worker.html", {"view": view}, session=session, active_page="research")

    @app.get("/review", response_class=HTMLResponse)
    async def review_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        compare_from = request.query_params.get("compare_from")
        compare_to = request.query_params.get("compare_to")
        view = app.state.service.review_view(
            source_id=str(request.query_params.get("source_id") or ""),
            episode_id=str(request.query_params.get("episode_id") or ""),
            review_state=str(request.query_params.get("review_state") or ""),
            pending_only=request.query_params.get("pending_only") in {"1", "true", "on", "yes"},
            observation_id=str(request.query_params.get("observation_id") or ""),
            compare_from=int(compare_from) if compare_from and str(compare_from).isdigit() else None,
            compare_to=int(compare_to) if compare_to and str(compare_to).isdigit() else None,
            decision=str(request.query_params.get("decision") or ""),
        )
        return render(request, "review.html", {"view": view}, session=session, active_page="review")

    @app.get("/quality", response_class=HTMLResponse)
    async def quality_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.quality_view(source_id=str(request.query_params.get("source_id") or ""))
        return render(request, "quality.html", {"view": view}, session=session, active_page="settings")

    @app.get("/rights", response_class=HTMLResponse)
    async def rights_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.rights_view(
            source_id=str(request.query_params.get("source_id") or ""),
            episode_id=str(request.query_params.get("episode_id") or ""),
        )
        return render(request, "rights.html", {"view": view}, session=session, active_page="publish")

    @app.get("/publication", response_class=HTMLResponse)
    async def publication_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        output_dir = str(request.query_params.get("output_dir") or "")
        view = app.state.service.publication_view(
            source_id=str(request.query_params.get("source_id") or ""),
            channel=str(request.query_params.get("channel") or ""),
            output_dir=output_dir,
            verify=request.query_params.get("verify") in {"1", "true", "yes"} or bool(output_dir),
        )
        return render(request, "publication.html", {"view": view}, session=session, active_page="publish")

    @app.get("/git", response_class=HTMLResponse)
    async def git_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.git_view(
            source_id=str(request.query_params.get("source_id") or ""),
            channel=str(request.query_params.get("channel") or ""),
            output_dir=str(request.query_params.get("output_dir") or ""),
            verify_requested=request.query_params.get("verify") in {"1", "true", "yes"},
        )
        return render(request, "git.html", {"view": view}, session=session, active_page="publish")

    @app.get("/prompts", response_class=HTMLResponse)
    async def prompts_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        version = request.query_params.get("version")
        from_version = request.query_params.get("from_version") or request.query_params.get("compare_from")
        to_version = request.query_params.get("to_version") or request.query_params.get("compare_to")
        view = app.state.service.prompts_view(
            template_id=str(request.query_params.get("template_id") or ""),
            version=int(version) if version and str(version).isdigit() else None,
            from_version=int(from_version) if from_version and str(from_version).isdigit() else None,
            to_version=int(to_version) if to_version and str(to_version).isdigit() else None,
        )
        return render(request, "prompts.html", {"view": view}, session=session, active_page="settings")

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        view = app.state.service.settings_view(verify_backup_id=str(request.query_params.get("verify_backup") or ""))
        return render(request, "settings.html", {"view": view}, session=session, active_page="settings")

    @app.get("/settings/smoke", response_class=HTMLResponse)
    async def smoke_page(request: Request):
        session = require_page_session(request)
        if isinstance(session, RedirectResponse):
            return session
        ingest_summary = None
        if request.query_params.get("notice") == "proposals_ingested":
            ingest_summary = {
                key: int(request.query_params.get(key) or 0)
                for key in ("accepted", "duplicates", "quarantined", "rejected", "errors")
            }
            ingest_summary["files_seen"] = sum(
                ingest_summary[key] for key in ("accepted", "duplicates", "quarantined", "rejected")
            )
        view = app.state.service.smoke_view(
            job_id=str(request.query_params.get("job_id") or ""),
            ingest_summary=ingest_summary,
        )
        return render(request, "smoke.html", {"view": view}, session=session, active_page="settings")

    @app.get("/settings/smoke/poll")
    async def settings_smoke_poll(request: Request):
        session = get_session(request)
        if session is None:
            return JSONResponse({"code": "SESSION_REQUIRED", "message": "Sign in to poll proposal files."}, status_code=401)
        if not session_has_permission(session, "view"):
            return JSONResponse({"code": "PERMISSION_DENIED", "message": "This session cannot view this job."}, status_code=403)
        job_id = str(request.query_params.get("job_id") or "").strip()
        if not job_id:
            return JSONResponse({"code": "QUEUE_JOB_UNKNOWN", "message": "A job_id is required."}, status_code=400)
        try:
            payload = app.state.service.poll_proposals(job_id)
        except ConsoleActionError as exc:
            return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status_code)
        return JSONResponse(payload)

    # ------------------------------------------------------------------
    # State-changing actions (POST)

    @app.post("/research/select")
    async def research_select(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.enqueue_from_form(
            source_id=str(form.get("source_id") or "").strip(),
            episode_ids=form.get("episode_ids") or [],
            adapter=str(form.get("adapter") or ""),
            template_id=str(form.get("template_id") or ""),
            batch_size=form.get("batch_size"),
            budget_minutes=form.get("budget_minutes"),
            max_attempts=form.get("max_attempts"),
            priority=form.get("priority"),
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/research?job_id={quote(str(result.get('job_id')), safe='')}&notice=job_created",
            status_code=303,
        )

    @app.post("/research/recover")
    async def research_recover(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.recover_expired(actor=actor_for(session), role=str(session.get("role")))
        job_id = str(form.get("job_id") or "").strip()
        target = f"/research?job_id={quote(job_id, safe='')}&notice=queue_recovered&count={int(result.get('expired_job_count') or 0)}" if job_id else f"/research?notice=queue_recovered&count={int(result.get('expired_job_count') or 0)}"
        return RedirectResponse(url=target, status_code=303)

    @app.post("/research/{job_id}/prepare")
    async def research_prepare(request: Request, job_id: str):
        session, form = await guard_post(request, "worker")
        app.state.service.generate_prompt(
            job_id,
            budget_minutes=form.get("budget_minutes"),
            new_session=False,
            confirm=False,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/research?job_id={quote(job_id, safe='')}&notice=prompt_generated",
            status_code=303,
        )

    @app.post("/research/{job_id}/continue")
    async def research_continue(request: Request, job_id: str):
        session, form = await guard_post(request, "worker")
        confirm = str(form.get("confirm") or "").lower() in {"yes", "on", "true", "1"}
        app.state.service.generate_prompt(
            job_id,
            budget_minutes=form.get("budget_minutes"),
            new_session=True,
            confirm=confirm,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/research?job_id={quote(job_id, safe='')}&notice=prompt_generated",
            status_code=303,
        )

    @app.post("/research/{job_id}/ingest")
    async def research_ingest(request: Request, job_id: str):
        session, _form = await guard_post(request, "worker")
        result = app.state.service.ingest_job(job_id, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=(
                f"/research?job_id={quote(job_id, safe='')}&notice=proposals_ingested"
                f"&accepted={int(result.get('accepted_count') or 0)}"
                f"&duplicates={int(result.get('duplicate_count') or 0)}"
                f"&quarantined={int(result.get('quarantined_count') or 0)}"
                f"&rejected={int(result.get('rejected_count') or 0)}"
                f"&errors={len(result.get('errors') or [])}"
            ),
            status_code=303,
        )

    @app.post("/settings/smoke/prepare")
    async def settings_smoke_prepare(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.prepare_synthetic_smoke_from_form(
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/settings/smoke?job_id={quote(str(result.get('job_id') or ''), safe='')}&notice=synthetic_smoke_prepared",
            status_code=303,
        )

    @app.post("/settings/smoke/outcome")
    async def settings_smoke_outcome(request: Request):
        session, form = await guard_post(request, "worker")
        app.state.service.record_smoke_outcome_from_form(
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(url="/settings/smoke?notice=synthetic_smoke_recorded", status_code=303)

    @app.post("/settings/smoke/{job_id}/ingest")
    async def settings_smoke_ingest(request: Request, job_id: str):
        session, _form = await guard_post(request, "worker")
        result = app.state.service.ingest_job(job_id, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=(
                f"/settings/smoke?job_id={quote(job_id, safe='')}&notice=proposals_ingested"
                f"&accepted={int(result.get('accepted_count') or 0)}"
                f"&duplicates={int(result.get('duplicate_count') or 0)}"
                f"&quarantined={int(result.get('quarantined_count') or 0)}"
                f"&rejected={int(result.get('rejected_count') or 0)}"
                f"&errors={len(result.get('errors') or [])}"
            ),
            status_code=303,
        )

    @app.post("/queue/enqueue")
    async def queue_enqueue(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.enqueue_from_form(
            source_id=str(form.get("source_id") or "").strip(),
            episode_ids=form.get("episode_ids") or [],
            adapter=str(form.get("adapter") or ""),
            template_id=str(form.get("template_id") or ""),
            batch_size=form.get("batch_size"),
            budget_minutes=form.get("budget_minutes"),
            max_attempts=form.get("max_attempts"),
            priority=form.get("priority"),
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/worker?job_id={quote(str(result.get('job_id')), safe='')}&notice=job_created",
            status_code=303,
        )

    @app.post("/queue/recover")
    async def queue_recover(request: Request):
        session, _form = await guard_post(request, "worker")
        result = app.state.service.recover_expired(actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=f"/queue?notice=queue_recovered&count={int(result.get('expired_job_count') or 0)}",
            status_code=303,
        )

    @app.post("/queue/{job_id}/{action}")
    async def queue_action(request: Request, job_id: str, action: str):
        session, form = await guard_post(request, "worker")
        if action not in {"pause", "resume", "retry", "cancel"}:
            raise ConsoleActionError("QUEUE_ACTION_UNKNOWN", "Unknown queue action.", status_code=404)
        confirm = str(form.get("confirm") or "").lower() in {"yes", "on", "true", "1"}
        app.state.service.queue_action(
            job_id,
            action,
            actor=actor_for(session),
            role=str(session.get("role")),
            confirm=confirm,
            reason=str(form.get("reason") or "").strip(),
            reason_code=str(form.get("reason_code") or "").strip(),
            message=str(form.get("message") or "").strip(),
        )
        return RedirectResponse(url=f"/queue?job_id={quote(job_id, safe='')}&notice=job_{action}", status_code=303)

    @app.post("/worker/{job_id}/prompt")
    async def worker_prompt(request: Request, job_id: str):
        session, form = await guard_post(request, "worker")
        new_session = str(form.get("new_session") or "").lower() in {"yes", "on", "true", "1"}
        confirm = str(form.get("confirm") or "").lower() in {"yes", "on", "true", "1"}
        app.state.service.generate_prompt(
            job_id,
            budget_minutes=form.get("budget_minutes"),
            new_session=new_session,
            confirm=confirm,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/worker?job_id={quote(job_id, safe='')}&notice=prompt_generated",
            status_code=303,
        )

    @app.post("/worker/{job_id}/ingest")
    async def worker_ingest(request: Request, job_id: str):
        session, _form = await guard_post(request, "worker")
        result = app.state.service.ingest_job(job_id, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=(
                f"/worker?job_id={quote(job_id, safe='')}&notice=proposals_ingested"
                f"&accepted={int(result.get('accepted_count') or 0)}"
                f"&duplicates={int(result.get('duplicate_count') or 0)}"
                f"&quarantined={int(result.get('quarantined_count') or 0)}"
                f"&rejected={int(result.get('rejected_count') or 0)}"
                f"&errors={len(result.get('errors') or [])}"
            ),
            status_code=303,
        )

    @app.post("/review/{observation_id}/edit")
    async def review_edit(request: Request, observation_id: str):
        session, form = await guard_post(request, "review")
        app.state.service.edit_observation_from_form(
            observation_id,
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/review?observation_id={quote(observation_id, safe='')}&notice=observation_saved",
            status_code=303,
        )

    @app.post("/review/{observation_id}/decision")
    async def review_decision(request: Request, observation_id: str):
        session, form = await guard_post(request, "review")
        app.state.service.review_decision_from_form(
            observation_id,
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/review?observation_id={quote(observation_id, safe='')}&notice=decision_recorded",
            status_code=303,
        )

    @app.post("/review/batch")
    async def review_batch(request: Request):
        session, form = await guard_post(request, "review")
        result = app.state.service.batch_review_from_form(
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=(
                f"/review?notice=batch_review_complete&approved={int(result.get('approved_count') or 0)}"
                f"&blocked={int(result.get('blocked_count') or 0)}"
            ),
            status_code=303,
        )

    @app.post("/rights/{source_id}/decide")
    async def rights_decide(request: Request, source_id: str):
        session, form = await guard_post(request, "rights")
        app.state.service.record_rights_from_form(
            source_id,
            episode_id=str(form.get("episode_id") or "").strip(),
            form=form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        episode_id = str(form.get("episode_id") or "").strip()
        url = f"/rights?source_id={quote(source_id, safe='')}&notice=rights_recorded"
        if episode_id:
            url += f"&episode_id={quote(episode_id, safe='')}"
        return RedirectResponse(url=url, status_code=303)

    @app.post("/rights/{source_id}/revoke")
    async def rights_revoke(request: Request, source_id: str):
        session, form = await guard_post(request, "rights")
        app.state.service.revoke_rights_from_form(
            source_id,
            episode_id=str(form.get("episode_id") or "").strip(),
            form=form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        episode_id = str(form.get("episode_id") or "").strip()
        url = f"/rights?source_id={quote(source_id, safe='')}&notice=rights_revoked"
        if episode_id:
            url += f"&episode_id={quote(episode_id, safe='')}"
        return RedirectResponse(url=url, status_code=303)

    @app.post("/publication/{source_id}/generate")
    async def publication_generate(request: Request, source_id: str):
        session, form = await guard_post(request, "publication")
        result = app.state.service.generate_publication_from_form(
            source_id,
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=(
                f"/publication?source_id={quote(source_id, safe='')}"
                f"&channel={quote(str(result.get('channel') or ''), safe='')}"
                f"&output_dir={quote(str(result.get('output_dir') or ''), safe='')}&notice=published"
            ),
            status_code=303,
        )

    @app.post("/publication/{source_id}/verify")
    async def publication_verify(request: Request, source_id: str):
        session, form = await guard_post(request, "publication")
        app.state.service.verify_publication_from_form(
            source_id,
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        channel = str(form.get("channel") or "")
        output_dir = str(form.get("output_dir") or "")
        return RedirectResponse(
            url=(
                f"/publication?source_id={quote(source_id, safe='')}&channel={quote(channel, safe='')}"
                f"&output_dir={quote(output_dir, safe='')}&verify=1&notice=verified"
            ),
            status_code=303,
        )

    @app.post("/publication/{source_id}/rollback")
    async def publication_rollback(request: Request, source_id: str):
        session, form = await guard_post(request, "publication")
        result = app.state.service.rollback_publication_from_form(
            source_id,
            form,
            actor=str(form.get("reviewer_id") or "").strip() or actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=(
                f"/publication?source_id={quote(source_id, safe='')}"
                f"&output_dir={quote(str(result.get('output_dir') or ''), safe='')}&notice=rolled_back"
            ),
            status_code=303,
        )

    def git_redirect_url(form: Mapping[str, Any], notice: str) -> str:
        source_id = str(form.get("source_id") or "").strip()
        channel = str(form.get("channel") or "").strip()
        output_dir = str(form.get("output_dir") or "").strip()
        target = f"/git?source_id={quote(source_id, safe='')}&channel={quote(channel, safe='')}&notice={notice}"
        if output_dir:
            target += f"&output_dir={quote(output_dir, safe='')}"
        return target

    @app.post("/git/branch")
    async def git_branch(request: Request):
        session, form = await guard_post(request, "git")
        app.state.service.git_create_branch(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(url=git_redirect_url(form, "git_branch_created"), status_code=303)

    @app.post("/git/commit")
    async def git_commit_route(request: Request):
        session, form = await guard_post(request, "git")
        app.state.service.git_commit(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(url=git_redirect_url(form, "git_committed"), status_code=303)

    @app.post("/git/push")
    async def git_push_route(request: Request):
        session, form = await guard_post(request, "git")
        app.state.service.git_push(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(url=git_redirect_url(form, "git_pushed"), status_code=303)

    @app.post("/git/pr")
    async def git_pr_route(request: Request):
        session, form = await guard_post(request, "git")
        app.state.service.git_open_pr(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(url=git_redirect_url(form, "git_pr_opened"), status_code=303)

    @app.post("/worker/smoke/prepare")
    async def worker_smoke_prepare(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.prepare_synthetic_smoke_from_form(
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/worker?job_id={quote(str(result.get('job_id') or ''), safe='')}&notice=synthetic_smoke_prepared",
            status_code=303,
        )

    @app.post("/worker/smoke/outcome")
    async def worker_smoke_outcome(request: Request):
        session, form = await guard_post(request, "worker")
        app.state.service.record_smoke_outcome_from_form(
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(url="/worker?notice=synthetic_smoke_recorded", status_code=303)

    @app.post("/prompts/{template_id}/versions")
    async def prompt_version(request: Request, template_id: str):
        session, form = await guard_post(request, "worker")
        result = app.state.service.create_template_version_from_form(
            template_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/prompts?template_id={quote(template_id, safe='')}&version={int(result.get('version') or 0)}&notice=version_created",
            status_code=303,
        )

    @app.post("/prompts/{template_id}/activate")
    async def prompt_activate(request: Request, template_id: str):
        session, form = await guard_post(request, "worker")
        result = app.state.service.activate_template_from_form(
            template_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        version = result.get("version") or form.get("version") or ""
        return RedirectResponse(
            url=f"/prompts?template_id={quote(template_id, safe='')}&version={quote(str(version), safe='')}&notice=template_activated",
            status_code=303,
        )

    @app.post("/prompts/{template_id}/rollback")
    async def prompt_rollback(request: Request, template_id: str):
        session, form = await guard_post(request, "worker")
        result = app.state.service.rollback_template_from_form(
            template_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        version = result.get("version") or result.get("active_version") or form.get("to_version") or ""
        return RedirectResponse(
            url=f"/prompts?template_id={quote(template_id, safe='')}&version={quote(str(version), safe='')}&notice=template_rolled_back",
            status_code=303,
        )

    @app.post("/registry/{source_id}")
    async def registry_update(request: Request, source_id: str):
        session, form = await guard_post(request, "worker")
        app.state.service.update_source_from_form(
            source_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        return RedirectResponse(
            url=f"/registry?notice=source_updated&source_id={quote(source_id, safe='')}",
            status_code=303,
        )

    @app.post("/settings")
    async def settings_save(request: Request):
        session, form = await guard_post(request, "worker")
        app.state.service.save_settings_from_form(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(url="/settings?notice=settings_saved", status_code=303)

    @app.post("/settings/backups")
    async def backup_create(request: Request):
        session, form = await guard_post(request, "worker")
        result = app.state.service.create_backup_from_form(form, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=f"/settings?notice=backup_created&backup_id={quote(str(result.get('backup_id') or ''), safe='')}",
            status_code=303,
        )

    @app.post("/settings/backups/{backup_id}/verify")
    async def backup_verify(request: Request, backup_id: str):
        session, _form = await guard_post(request, "worker")
        app.state.service.verify_backup_from_form(backup_id, actor=actor_for(session), role=str(session.get("role")))
        return RedirectResponse(
            url=f"/settings?verify_backup={quote(backup_id, safe='')}&notice=backup_verified",
            status_code=303,
        )

    @app.post("/settings/backups/restore")
    async def backup_restore_form(request: Request):
        session, form = await guard_post(request, "worker")
        backup_id = str(form.get("backup_id") or "").strip()
        if not backup_id:
            raise ConsoleActionError("BACKUP_ID_REQUIRED", "Select a backup to restore.")
        result = app.state.service.restore_backup_from_form(
            backup_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        if result.get("dry_run"):
            return RedirectResponse(
                url=f"/settings?notice=backup_restore_dry_run&backup_id={quote(backup_id, safe='')}",
                status_code=303,
            )
        return RedirectResponse(
            url=(
                f"/settings?notice=backup_restored&backup_id={quote(backup_id, safe='')}"
                f"&pre_restore={quote(str(result.get('pre_restore_backup_id') or ''), safe='')}"
            ),
            status_code=303,
        )

    @app.post("/settings/backups/{backup_id}/restore")
    async def backup_restore(request: Request, backup_id: str):
        session, form = await guard_post(request, "worker")
        result = app.state.service.restore_backup_from_form(
            backup_id,
            form,
            actor=actor_for(session),
            role=str(session.get("role")),
        )
        if result.get("dry_run"):
            return RedirectResponse(
                url=f"/settings?notice=backup_restore_dry_run&backup_id={quote(backup_id, safe='')}",
                status_code=303,
            )
        return RedirectResponse(
            url=(
                f"/settings?notice=backup_restored&backup_id={quote(backup_id, safe='')}"
                f"&pre_restore={quote(str(result.get('pre_restore_backup_id') or ''), safe='')}"
            ),
            status_code=303,
        )

    return app


__all__ = ["create_app", "NAV_ITEMS"]
