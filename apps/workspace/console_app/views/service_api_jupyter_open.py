"""Hand a signed-in user over to their own JupyterLab on the notebook site (design 6.2).

``POST /apps/console/services/<owner>/<slug>/jupyter/open/`` (hub CSRF,
same origin). The answer is a small page that form-POSTs a 60-second,
single-use token to ``https://<label>.<NB_DOMAIN>/_scitex/handoff``. A form
POST keeps the token out of URLs, browser history and Referer headers. Only
the session's own user is handed over; anyone else gets the same 404 as a
missing project.
"""

from __future__ import annotations

from html import escape

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from ..models import ProjectService
from ..services.jupyter_lab._access import ACTIVE, SERVICE_TYPE, member_project_or_404
from ..services.jupyter_lab._isolated import require_notebook_domain
from ..services.jupyter_lab._isolation import JupyterNotIsolated, is_isolated_row
from ..services.jupyter_lab._origin import LANDINGS, mint_handoff, session_host
from ..services.jupyter_lab._settings import _raw
from ..services.jupyter_lab._status import refresh_status


def _scheme() -> str:
    # https in every deployment; plain http only for a local test gateway.
    return "http" if _raw("NB_SCHEME") == "http" else "https"


@login_required
@require_POST
def jupyter_open(request, username: str, project_slug: str):
    project = member_project_or_404(request.user, username, project_slug)
    service = (
        ProjectService.objects.filter(
            project=project,
            user=request.user,
            service_type=SERVICE_TYPE,
            status__in=ACTIVE,
        )
        .order_by("-started_at")
        .first()
    )
    if service is None or not is_isolated_row(service):
        raise Http404("No JupyterLab session")
    target = request.POST.get("target", "lab")
    if target not in LANDINGS:
        return JsonResponse({"success": False, "error": "unknown target"}, status=400)
    if refresh_status(service) != "running":
        return JsonResponse({"success": False, "status": service.status}, status=409)
    try:
        nb_domain = require_notebook_domain()
        token = mint_handoff(service, request.user, landing=target)
    except JupyterNotIsolated as exc:
        return JsonResponse(
            {"success": False, "error": str(exc.messages[0])}, status=503
        )
    action = f"{_scheme()}://{session_host(service.config['origin_label'], nb_domain)}/_scitex/handoff"
    body = (
        "<!doctype html><html><head><meta charset=utf-8>"
        '<meta name="referrer" content="strict-origin"><title>Opening JupyterLab</title></head>'
        f'<body><form method="post" action="{escape(action)}">'
        f'<input type="hidden" name="token" value="{escape(token)}">'
        '<button type="submit">Open JupyterLab</button></form>'
        "<script>document.forms[0].submit()</script></body></html>"
    )
    response = HttpResponse(body)
    # strict-origin: the browser sends the real hub Origin with the form POST
    # (no-referrer would send Origin: null); the gateway accepts only that
    # exact origin (review L1).
    response["Referrer-Policy"] = "strict-origin"
    response["Cache-Control"] = "no-store"
    response["X-Frame-Options"] = "DENY"
    return response
