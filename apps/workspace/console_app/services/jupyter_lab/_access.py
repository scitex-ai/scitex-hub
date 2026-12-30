"""Who may reach a project's JupyterLab, and where the hub connects for it.

The target of the proxy is decided ONLY here, from the database row of the
project named in the URL path. No request parameter (``?port=``, ``?host=``,
headers) takes part: the old ``?port=`` proxy let any signed-in tenant reach
another tenant's localhost Jupyter (CodeQL #9385), which is why this module
looks a service up by ``(project, service_type)`` and re-validates the stored
host and port against the configured gateway and port range before any
socket opens.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from urllib.parse import quote

from django.http import Http404

from apps.infra.project_app.models.repository.project import active_membership_q
from apps.workspace.console_app.models import ProjectService

from ._isolation import is_isolated_row
from ._settings import JupyterSettings

SERVICE_TYPE = "jupyter"
#: Workloads of an isolated session (the helper's closed enum).
WORKLOADS = ("jupyter", "terminal")
ACTIVE = ("starting", "running")


class JupyterUnavailable(Exception):
    """The project has no running JupyterLab the hub may connect to."""


@dataclass(frozen=True)
class Target:
    service_id: str
    host: str
    port: int
    token: str
    base_url: str


def base_url_for(project) -> str:
    return f"/{project.owner.username}/{project.slug}/jupyter/"


def owner_only() -> bool:
    """``SCITEX_HUB_JUPYTER_OWNER_ONLY`` (Django setting, then env); default ON.

    A JupyterLab is code execution as the owner's compute uid on the node. Until
    job-uid sandboxing (network egress to the host's internal services,
    filesystem reach) has been reviewed, members get no JupyterLab: only an
    explicit false value (``0``/``false``/``no``/``off``) admits them.
    """
    import os

    from django.conf import settings

    raw = getattr(settings, "SCITEX_HUB_JUPYTER_OWNER_ONLY", None)
    if raw is None:
        raw = os.environ.get("SCITEX_HUB_JUPYTER_OWNER_ONLY", "")
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in ("0", "false", "no", "off")


def has_project_access(user, project) -> bool:
    """Owner only by default; owner or member when OWNER_ONLY is off.

    Public visibility and staff grant nothing here: a JupyterLab is a shell on
    the compute node, not a page to read."""
    if not getattr(user, "is_authenticated", False):
        return False
    if project.owner_id == user.pk:
        return True
    if owner_only():
        return False
    return project.memberships.filter(active_membership_q(), user=user).exists()


def member_project_or_404(user, owner: str, slug: str):
    """The project at ``/<owner>/<slug>/`` if ``user`` is its owner or member.

    Anything else raises the same ``Http404`` as a missing project, so a
    response never tells a stranger that a private project exists.
    """
    from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug

    try:
        project = get_project_by_owner_slug(owner, slug)
    except Http404:
        raise Http404("Project not found") from None
    if not has_project_access(user, project):
        raise Http404("Project not found")
    return project


def active_service(project):
    return (
        ProjectService.objects.filter(
            project=project, service_type=SERVICE_TYPE, status__in=ACTIVE
        )
        .order_by("-started_at")
        .first()
    )


def target_for(service, cfg: JupyterSettings) -> Target:
    """Validate a service row as a connect target, or raise JupyterUnavailable.

    Every value comes from the row the hub wrote at launch; each is checked
    again here against the CURRENT configuration, so a stale or tampered row
    can never point the hub anywhere but the configured gateway and range.
    """
    if not is_isolated_row(service):
        # Rows of the removed launcher ran as the hub's own uid: never again.
        raise JupyterUnavailable("service was not started by the isolated launcher")
    config = service.config or {}
    host = config.get("gateway_host")
    if host != cfg.gateway_host:
        raise JupyterUnavailable("service gateway does not match the configured one")
    port = service.port
    if not cfg.port_allowed(port) or config.get("port", port) != port:
        raise JupyterUnavailable("service port is outside the configured range")
    token = config.get("token")
    if not isinstance(token, str) or len(token) < 32:
        raise JupyterUnavailable("service has no token")
    base_url = config.get("base_url")
    if base_url != base_url_for(service.project):
        raise JupyterUnavailable("service base_url does not match its project")
    return Target(str(service.service_id), host, port, token, base_url)


def upstream_path(base_url: str, rest: str) -> str:
    """``base_url`` + ``rest``, refusing anything that could leave base_url.

    ``rest`` is the decoded path tail from the URL resolver. A scheme,
    backslash, control character or ``..``/``.`` segment is refused (ValueError);
    the result is re-quoted so it is a plain path under ``base_url``.
    """
    rest = rest or ""
    if "\\" in rest or "://" in rest or rest.startswith("/"):
        raise ValueError("bad path")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in rest):
        raise ValueError("bad path")
    if any(seg in ("..", ".") for seg in rest.split("/")):
        raise ValueError("bad path")
    path = base_url + quote(rest, safe="/~!$&'()*+,;=:@-._")
    normal = posixpath.normpath(path) + ("/" if path.endswith("/") else "")
    if not normal.startswith(base_url):
        raise ValueError("bad path")
    return path
