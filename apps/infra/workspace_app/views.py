#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
User workspace views

The Workspace page manages the signed-in user's computing environment: the
per-user allocation the project terminal runs in (SLURM job + Apptainer image
under the user's own compute uid). Start/resume, stop, delete and status act
only on ``request.user``; every failure is shown in fixed wording and the
detail is logged (services/environment.py).

Running a command from a program is the compute-jobs API
(``compute.jobs.create``), not this page; see ``exec_command``.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST
from scitex_logging import getLogger

from .services import environment

logger = getLogger(__name__)

#: Where a program runs a command in the user's environment (leaf scitex-hpc,
#: opt-in on the hub through the operation allowlist, metered per job).
COMPUTE_JOBS_API = "/api/v1/compute/jobs"
COMPUTE_JOBS_OPERATION = "compute.jobs.create"


def _own_projects(user):
    from apps.infra.project_app.models.repository.project import Project

    # An organisation's project opens in the organisation's Workspace, never
    # in its creator's (environment.workspace_homes).
    return Project.objects.filter(owner=user, org_owner__isnull=True).order_by(
        "-updated_at"
    )


def _compute_jobs_enabled() -> bool:
    from django.conf import settings

    enabled = getattr(settings, "SCITEX_API_ENABLED_OPERATIONS", ())
    return COMPUTE_JOBS_OPERATION in enabled


def _safe_status(user) -> dict:
    try:
        return environment.status(user)
    except environment.EnvironmentUnavailable as exc:
        return {"state": "unavailable", "message": exc.user_message}


@login_required
@require_GET
def workspace_dashboard(request):
    """The user's computing environment: state and Start/Stop/Delete."""
    from .models import UserWorkspace

    env = _safe_status(request.user)
    if env.get("failed"):
        messages.error(
            request,
            _("The workspace could not start. Please try again in a few minutes."),
        )
    context = {
        "env": env,
        "state": env.get("state"),
        "projects": _own_projects(request.user)[:50],
        "workspace": UserWorkspace.objects.filter(user=request.user).first(),
        "idle_stop_minutes": env.get("idle_stop_minutes"),
        # Mention the API only where this server serves it (allowlist opt-in).
        "compute_jobs_api": COMPUTE_JOBS_API if _compute_jobs_enabled() else "",
    }
    return render(request, "workspace_app/dashboard.html", context)


@login_required
@require_POST
def start_workspace(request):
    """Start or resume the user's environment (answers at once; it boots in
    the background and the page polls the status)."""
    projects = _own_projects(request.user)
    slug = request.POST.get("project", "")
    project = projects.filter(slug=slug).first() if slug else projects.first()
    if project is None:
        messages.error(
            request, _("Create a project first; it opens in your SciTeX Workspace.")
        )
        return redirect("workspace_app:dashboard")
    # The spend gate, the start and its record: environment.request_start,
    # the same start a SciTeX tool run uses (console_app user_workspace).
    from apps.infra.spend_app.services import gate

    try:
        environment.request_start(request.user, project)
    except gate.Refused as refused:
        messages.error(request, refused.message)
        return redirect("workspace_app:dashboard")
    except environment.EnvironmentUnavailable as exc:
        messages.error(request, exc.user_message)
        return redirect("workspace_app:dashboard")
    messages.success(request, _("Your SciTeX Workspace is starting."))
    return redirect("workspace_app:dashboard")


@login_required
@require_POST
def stop_workspace(request):
    """Stop (pause) the environment. Files stay; Start resumes."""
    from .models import UserWorkspace

    try:
        environment.stop(request.user)
    except environment.EnvironmentUnavailable as exc:
        messages.error(request, exc.user_message)
        return redirect("workspace_app:dashboard")
    record = UserWorkspace.objects.filter(user=request.user).first()
    if record is not None:
        record.mark_stopped()
    messages.success(
        request,
        _("Your SciTeX Workspace is stopped. Your files are kept; nothing is billed."),
    )
    return redirect("workspace_app:dashboard")


@login_required
@require_POST
def delete_workspace(request):
    """Delete the environment: stop it, release every job it holds, forget it.
    Project files are not touched."""
    from .models import UserWorkspace

    try:
        environment.delete(request.user)
    except environment.EnvironmentUnavailable as exc:
        messages.error(request, exc.user_message)
        return redirect("workspace_app:dashboard")
    UserWorkspace.objects.filter(user=request.user).delete()
    messages.success(
        request, _("Your SciTeX Workspace is deleted. Your project files are kept.")
    )
    return redirect("workspace_app:dashboard")


@login_required
@require_GET
def workspace_status_api(request):
    """State of the user's environment, for the page's polling."""
    env = _safe_status(request.user)
    body = {
        "status": env.get("state"),
        "idle_stop_minutes": env.get("idle_stop_minutes"),
    }
    if "idle_seconds" in env:
        body["idle_seconds"] = env["idle_seconds"]
    if env.get("image_id"):
        body["image_id"] = env["image_id"]
    if env.get("failed"):
        body["failed"] = True
    if "message" in env:
        body["message"] = env["message"]
    return JsonResponse(body)


def exec_command(request, *args, **kwargs):
    """Gone: point programs at the compute-jobs API.

    This endpoint used to run the posted command through ``docker exec`` in a
    container driven from the web application. A program runs a command in
    the user's environment through ``compute.jobs.create`` (``POST
    /api/v1/compute/jobs`` with an API key): isolated per user, metered per
    job, and enabled per server through the operation allowlist. People type
    commands in the project terminal. The body is never read.
    """
    return JsonResponse(
        {
            "success": False,
            "error": (
                "This endpoint is retired. To run a command from a program, "
                "submit a compute job; to type commands, use the project terminal."
            ),
            "use": {
                "operation": COMPUTE_JOBS_OPERATION,
                "method": "POST",
                "path": COMPUTE_JOBS_API,
                "auth": "Authorization: Bearer <API key>",
            },
        },
        status=410,
    )


def ssh_bridge_authorize(request):
    """nginx ``auth_request`` target for the SSH-over-WebSocket bridge.

    204 when the request carries a signed-in Hub session or an active API key
    (``Authorization: Bearer ...``, for ``websocat -H`` in an ssh
    ProxyCommand); 401 otherwise. The SSH gateway behind the bridge then still
    requires one of the user's registered keys.
    """
    from django.http import HttpResponse

    from apps.infra.accounts_app.auth import authenticate_api_key

    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.is_active:
        return HttpResponse(status=204)
    api_key = authenticate_api_key(request)
    if api_key is not None and api_key.user.is_active:
        return HttpResponse(status=204)
    return HttpResponse(status=401)


def workspace_shell(request, module="chat"):
    """Shell page — renders once. Modules load via AJAX into right pane.

    Unauthenticated users are redirected to the landing page (not login)
    to avoid a confusing 404 or login-wall when visiting /workspace/ directly.
    """
    if not request.user.is_authenticated:
        return redirect("public_app:landing")

    # The legacy 3-pane robot-icon chat shell is RETIRED: the chat module now
    # renders as the snake-logo pane in the unified workspace layout. Redirect
    # any direct hit on the chat shell (/apps/workspace/chat/, and the bare
    # /apps/workspace/ which defaults to module="chat") to the canonical /chat/
    # route so the robot chat can never be reached again. Other modules
    # (console, editor) keep the shell — they are separate lanes.
    if module == "chat":
        return redirect("pane-chat")

    from apps.infra.project_app.services.project_utils import get_current_project

    current_project = get_current_project(request)
    return render(
        request,
        "workspace_app/shell.html",
        {
            "active_module": module,
            "current_project": current_project,
        },
    )


@login_required
def workspace_module_content(request, module):
    """AJAX endpoint — returns module partial HTML for injection into #ws-module-pane."""
    if not request.headers.get("X-Workspace-Shell"):
        from django.http import HttpResponseForbidden

        return HttpResponseForbidden("Direct access not allowed")

    # A person's app, private or published: its page is that person's file, so it
    # is shown in a frame of its own and never rendered here (user_app_page).
    from apps.workspace.apps_app.services import user_app_page

    from .registry import get_module

    mod_config = None if module.startswith("dev__") else get_module(module)
    if module.startswith("dev__") or (
        mod_config and user_app_page.is_user_app(mod_config)
    ):
        return _serve_user_app(request, module)

    if not mod_config or not mod_config.partial_template:
        from django.http import HttpResponseNotFound

        return HttpResponseNotFound(format_html("Module '{}' not found", module))

    from apps.infra.project_app.services.project_utils import get_current_project

    current_project = (
        get_current_project(request) if request.user.is_authenticated else None
    )

    from ._api_docs_metadata import stamp_module_docs_response
    from .content import render_module_content

    return stamp_module_docs_response(
        render_module_content(request, mod_config, current_project), mod_config
    )


def _no_such_app(module):
    """One answer for "not yours" and "not there": a difference would tell
    which apps other people have."""
    from django.http import HttpResponseNotFound

    return HttpResponseNotFound(
        format_html("Dev module '{}' template not found", module)
    )


def _serve_user_app(request, module):
    """The frame of a person's app, in the Hub's page."""
    from django.urls import reverse

    from apps.workspace.apps_app.services import user_app_page

    app = user_app_page.find_app(request.user, module)
    if app is None:
        return _no_such_app(module)
    address = reverse("workspace_app:user_app_page", args=[module])
    query = request.GET.urlencode()
    return user_app_page.frame(app.label, f"{address}?{query}" if query else address)


@login_required
@require_GET
def user_app_page_view(request, module):
    """The page of a person's app: an answer without a part in the session."""
    from apps.workspace.apps_app.services import dev_app_runner, user_app_page

    app = user_app_page.find_app(request.user, module)
    if app is None:
        return _no_such_app(module)
    try:
        page = user_app_page.read_page(app)
        values = dev_app_runner.values_for(request, app)
        return user_app_page.page_response(user_app_page.fill(page, values))
    except (user_app_page.PageUnavailable, dev_app_runner.WorkspaceNotRunning) as exc:
        return user_app_page.message_response(str(exc))


# EOF
