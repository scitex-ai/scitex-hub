"""The isolated launcher: a JupyterLab per (project, user), started only through the host helper.

Design (scitex-hub GITIGNORED/design/jupyter-isolation-20261204.md, 5.1-5.3):

* the job runs as the STARTING user's compute uid (never the hub's, never
  another member's), with the project's group as its only shared group,
  inside host Apptainer with no network: all enforced by the root helper;
* each member starts and reaches only their own session; members with read
  permission get the project mounted read-only;
* the hub keeps no TCP target: Jupyter listens on a Unix socket in the
  session dir, and the browser path is the own-origin gateway (phase 3).
  Until then the hub proxy refuses these rows (no gateway_host), so starting
  a session does not expose it on the hub origin.

Every precondition is checked before anything is written. A helper refusal
leaves no service row and no workload row.
"""

from __future__ import annotations

import functools
import logging
import os
import re
import secrets
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.infra.project_app.models.repository.project import active_membership_q
from apps.workspace.console_app.models import ProjectService, WorkloadSession

from ..slurm.tags import SlurmTags
from ._access import ACTIVE, SERVICE_TYPE
from ._helper_client import HelperClient, HelperError
from ._isolation import ISOLATION_MARKER, JupyterNotIsolated
from ._settings import JupyterSettings, _raw, load_settings

logger = logging.getLogger(__name__)

DEFAULT_PROJECT_GID_BASE = 1_000_000
_DOMAIN_RE = re.compile(
    r"\A(?=.{1,253}\Z)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z"
)
_SOCKET_RE = re.compile(r"\A/[A-Za-z0-9._/-]{1,200}\Z")
WRITE_LEVELS = ("write", "admin")
WRITE_ROLES = ("owner", "admin")


def project_gid(project) -> int:
    """The project's group id on the compute host: base + primary key.

    Deterministic, so no allocation table is needed. The helper records
    project id -> (gid, path) on first use and refuses any later mismatch,
    which covers a restored database that reuses primary keys.
    """
    raw = getattr(settings, "SCITEX_HUB_PROJECT_GID_BASE", None)
    if raw is None:
        raw = os.environ.get("SCITEX_HUB_PROJECT_GID_BASE", "")
    base = int(raw) if str(raw).strip() else DEFAULT_PROJECT_GID_BASE
    return base + int(project.pk)


def _helper_socket() -> str:
    path = _raw("HELPER_SOCKET")
    if not path:
        raise JupyterNotIsolated(
            "JupyterLab is disabled: SCITEX_HUB_JUPYTER_HELPER_SOCKET is not set "
            "(no isolated launcher on this server)"
        )
    if not _SOCKET_RE.match(path):
        raise JupyterNotIsolated(
            "SCITEX_HUB_JUPYTER_HELPER_SOCKET has an invalid value"
        )
    return path


def _hub_hosts() -> list[str]:
    hosts = [
        h.lstrip(".").lower()
        for h in getattr(settings, "ALLOWED_HOSTS", [])
        if h != "*"
    ]
    for name in ("SESSION_COOKIE_DOMAIN", "CSRF_COOKIE_DOMAIN"):
        value = getattr(settings, name, None)
        if value:
            hosts.append(str(value).lstrip(".").lower())
    # ALLOWED_HOSTS may be only "*" (dev settings append it), which leaves
    # nothing to compare against. The configured hub origin is always a
    # concrete host, and the hand-off needs it anyway; without it, refuse
    # (review N5: fail closed, never skip the comparison).
    from ._origin import OriginRefused, hub_origin

    try:
        hosts.append(urlsplit(hub_origin()).hostname or "")
    except OriginRefused:
        raise JupyterNotIsolated(
            "JupyterLab is disabled: SCITEX_HUB_JUPYTER_HUB_ORIGIN (the hub's own origin) is not set"
        ) from None
    return [h for h in hosts if h]


@functools.lru_cache(maxsize=1)
def _psl():
    from publicsuffixlist import PublicSuffixList

    return PublicSuffixList()


def registrable_domain(host: str) -> str | None:
    """eTLD+1 of ``host`` by the Public Suffix List; None for IPs/single labels."""
    host = host.strip(".").lower()
    if not host or "." not in host or host.replace(".", "").isdigit() or ":" in host:
        return None
    return _psl().privatesuffix(host)


def require_notebook_domain() -> str:
    """The separate SITE notebooks are served from (design 6.4), or refuse.

    It must be set and look like a DNS name, and its registrable domain
    (eTLD+1, Public Suffix List) must differ from that of every hub host and
    hub cookie domain (review H2). A subdomain of the hub's site
    (``nb.scitex.ai``) is same-site with the hub: notebook pages could then
    toss cookies onto the hub and drive same-site requests, so it is refused.
    """
    domain = _raw("NB_DOMAIN").lower()
    if not domain:
        raise JupyterNotIsolated(
            "JupyterLab is disabled: SCITEX_HUB_JUPYTER_NB_DOMAIN (the notebook site) is not set"
        )
    if not _DOMAIN_RE.match(domain):
        raise JupyterNotIsolated("SCITEX_HUB_JUPYTER_NB_DOMAIN is not a valid domain")
    nb_site = registrable_domain(domain)
    for host in _hub_hosts():
        if host == domain or host.endswith("." + domain) or domain.endswith("." + host):
            raise JupyterNotIsolated(
                "SCITEX_HUB_JUPYTER_NB_DOMAIN must not be the hub's host, a parent or "
                "a subdomain of it, nor share its registrable domain"
            )
        hub_site = registrable_domain(host)
        if hub_site is not None and hub_site == nb_site:
            raise JupyterNotIsolated(
                f"SCITEX_HUB_JUPYTER_NB_DOMAIN shares the registrable domain {hub_site!r} "
                "with the hub; notebooks need a separate site"
            )
    return domain


def session_mode(user, project) -> str:
    """``rw`` for the owner and write/admin members, ``ro`` for read members."""
    if project.owner_id == user.pk:
        return "rw"
    membership = project.memberships.filter(active_membership_q(), user=user).first()
    if membership is None:
        raise ValidationError("JupyterLab: not a member of this project")
    if membership.permission_level in WRITE_LEVELS or membership.role in WRITE_ROLES:
        return "rw"
    return "ro"


def _pick_slot(cfg: JupyterSettings, project) -> int:
    """A per-project slot number for the row (``port`` column; no TCP port is used)."""
    used = set(
        ProjectService.objects.filter(project=project).values_list("port", flat=True)
    )
    for slot in range(cfg.port_min, cfg.port_max + 1):
        if slot not in used:
            return slot
    raise ValidationError("JupyterLab capacity reached for this project")


class IsolatedLauncher:
    def __init__(self, client: HelperClient):
        self.client = client

    @classmethod
    def from_settings(cls) -> "IsolatedLauncher":
        """Build the launcher, or raise :class:`JupyterNotIsolated` (fail closed)."""
        require_notebook_domain()
        from ._origin import handoff_key

        handoff_key()  # no own-origin hand-off possible without it
        client = HelperClient(_helper_socket())
        try:
            health = client.health()
        except HelperError as exc:
            raise JupyterNotIsolated(
                f"JupyterLab is disabled: the isolated launcher is not available ({exc.code})"
            )
        if health.get("sif_verified") is not True:
            raise JupyterNotIsolated(
                "JupyterLab is disabled: the container image failed its checksum"
            )
        return cls(client)

    # -- start ---------------------------------------------------------------

    def start(
        self, user, project, identity, workload: str = "jupyter"
    ) -> ProjectService:
        from ..workload_sessions import abandon_workload, begin_workload, bind_job
        from ._status import refresh_status

        cfg = load_settings()
        mode = session_mode(user, project)
        existing = (
            ProjectService.objects.filter(
                project=project, user=user, service_type=SERVICE_TYPE, status__in=ACTIVE
            )
            .order_by("-started_at")
            .first()
        )
        if (
            existing is not None
            and (existing.config or {}).get("isolation") == ISOLATION_MARKER
        ):
            refresh_status(existing, cfg)
            if existing.status in ACTIVE:
                return existing
        active_in_project = ProjectService.objects.filter(
            project=project, status__in=ACTIVE
        )
        if active_in_project.count() >= cfg.max_per_project:
            raise ValidationError(
                f"Service limit reached: at most {cfg.max_per_project} per project"
            )
        if (
            ProjectService.objects.filter(
                service_type=SERVICE_TYPE, status__in=ACTIVE
            ).count()
            >= cfg.max_total
        ):
            raise ValidationError("JupyterLab capacity reached; try again later")

        gid = project_gid(project)
        try:
            self.client.ensure_identity(identity.uid, user.username)
            self.client.ensure_project(
                project_id=project.pk,
                gid=gid,
                owner=project.owner.username,
                slug=project.slug,
                relabel=not active_in_project.exists(),
            )
        except HelperError as exc:
            raise ValidationError(
                f"JupyterLab could not prepare the project: {exc.code}"
            )

        token = secrets.token_urlsafe(32)
        with transaction.atomic():
            service = ProjectService.objects.create(
                project=project,
                user=user,
                service_type=SERVICE_TYPE,
                port=_pick_slot(cfg, project),
                status="starting",
                config={
                    "isolation": ISOLATION_MARKER,
                    "mode": mode,
                    "uid": identity.uid,
                    "gid": gid,
                    "token": token,
                    "origin_label": secrets.token_hex(13),
                    "workload": workload,
                },
            )
        row = begin_workload(
            user_id=user.pk,
            tags=SlurmTags.for_project(project.pk),
            workload=WorkloadSession.WORKLOAD_SERVICE,
            extra_tags={"scitex.service": str(service.service_id)},
            cpus=cfg.cpus,
            memory_gb=cfg.mem_gb,
            max_seconds=cfg.time_minutes * 60,
            label=SERVICE_TYPE,
        )
        try:
            out = self.client.submit(
                service_id=str(service.service_id),
                project_id=project.pk,
                uid=identity.uid,
                token=token,
                mode=mode,
                cpus=cfg.cpus,
                mem_gb=cfg.mem_gb,
                time_min=cfg.time_minutes,
                workload=workload,
            )
        except HelperError as exc:
            logger.error(
                "JupyterLab submit refused for project %s: %s", project.pk, exc.code
            )
            abandon_workload(row)
            service.delete()
            raise ValidationError(f"JupyterLab could not be started: {exc.code}")
        bind_job(row, out["job_id"])
        record_submit(service, out)
        logger.info(
            "JupyterLab %s submitted: job %s as uid %s (%s)",
            service.service_id, out["job_id"], identity.uid, mode,
        )  # fmt: skip
        return service


def record_submit(service, out: dict) -> None:
    """Write the helper's submit result onto the row, only while it is still
    active (re-review 2, R1). If the row was stopped while sbatch ran, the job
    exists: track it (``stopping``) and cancel it now; an unconfirmed cancel is
    retried like any other. A job is never left untracked."""
    from ._row import update_service
    from ._status import STOPPING, StopReason, stop_service

    job = {"slurm_job_id": str(out["job_id"]), "socket_path": out["socket_path"],
           "log_path": out["log_path"]}  # fmt: skip
    if update_service(service, config=job, status_in=ACTIVE):
        return
    update_service(service, config=job, status=STOPPING)
    stop_service(service, StopReason.LOST)
    raise ValidationError(
        "JupyterLab start was cancelled: the session was stopped meanwhile"
    )


# Stopping is NOT a launcher method: cancels go through a bare helper client
# in _status._cancel, so revocation never depends on the start-time checks.


def launcher_or_none() -> IsolatedLauncher | None:
    """The launcher if the host helper is configured and healthy; else None (no raise)."""
    try:
        return IsolatedLauncher.from_settings()
    except JupyterNotIsolated:
        return None
