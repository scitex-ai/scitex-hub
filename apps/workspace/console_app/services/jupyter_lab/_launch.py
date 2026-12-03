"""Launch a project's JupyterLab as a SLURM batch job on the pinned node.

The web app does not run JupyterLab itself (nested Apptainer was removed from
the internet-facing container as a security fix). It submits ``sbatch`` to the
node named by ``SCITEX_HUB_JUPYTER_NODE``, as the user's compute uid when the
hub runs as root, and records the job on the ``ProjectService`` row:

    config = {slurm_job_id, node, bind_ip, gateway_host, port, token,
              base_url, log_path}

The row starts as ``starting``; only :func:`refresh_status` may call it
``running`` (SLURM says RUNNING and Jupyter answers its API with the token).

The batch script is passed to ``sbatch`` on STDIN, never written to disk and
never in argv: it carries the per-service token (``JUPYTER_TOKEN``, which
jupyter_server reads as ``IdentityProvider.token``), so the token does not
appear in ``ps`` output or in a shared scripts directory.

Job output: ``sbatch --output=/dev/null``; the script itself appends
everything (preflight failures included) to a per-service log in the
starting user's home, ``~/.cache/scitex-hub/jupyter/<service_id>.log``.
slurmd opens ``--output`` before the script runs and cannot create missing
directories, so the script creates the directory (mode 700) and redirects.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import shlex
import subprocess
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.workspace.console_app.models import ProjectService, WorkloadSession

from ..compute_user import broker_is_root, compute_home, with_sbatch_identity
from ..slurm.tags import SlurmTags, with_slurm_tags
from ..user_process_env import user_process_env
from ._access import ACTIVE, SERVICE_TYPE, active_service, base_url_for
from ._settings import JupyterSettings, load_settings
from ._status import refresh_status

logger = logging.getLogger(__name__)

SBATCH_TIMEOUT = 15
_JOB_ID_RE = re.compile(r"\A[0-9]{1,20}\Z")


class SubmitError(Exception):
    """``sbatch`` refused the job or answered something that is not a job id."""


def _slurm_user_data_root() -> PurePosixPath:
    # Same variable and default as views/terminal/config.SLURM_USER_DATA_ROOT;
    # read directly because that module is replaced by a stub in some tests
    # (see services/terminal_broker/_paths.py).
    return PurePosixPath(
        os.environ.get("SCITEX_HUB_SLURM_USER_DATA_ROOT", "/opt/scitex/data/users")
    )


def host_dirs(user, project, *, as_root: bool) -> tuple[PurePosixPath, PurePosixPath]:
    """``(starting user's home, project dir)`` as the SLURM node sees them.

    Mirrors the terminal: a root broker uses the per-user compute homes
    (``compute_home``), otherwise the shared user-data root.
    """
    if as_root:
        home = PurePosixPath(str(compute_home(user.username)))
        owner_home = PurePosixPath(str(compute_home(project.owner.username)))
    else:
        root = _slurm_user_data_root()
        home = root / user.username
        owner_home = root / project.owner.username
    return home, owner_home / "proj" / project.slug


def build_batch_script(
    cfg: JupyterSettings,
    *,
    port: int,
    base_url: str,
    root_dir: str,
    token: str,
    log_path: str,
) -> str:
    """The batch script: log redirect, preflight, then ``exec`` JupyterLab."""
    q = shlex.quote
    py = q(cfg.python)
    jupyter = " ".join(
        [
            py,
            "-m jupyter lab",
            "--no-browser",
            f"--ip={q(cfg.bind_ip)}",
            f"--port={int(port)}",
            # Fail instead of silently moving to another port the hub
            # would never look at.
            "--ServerApp.port_retries=0",
            f"--ServerApp.base_url={q(base_url)}",
            f"--ServerApp.root_dir={q(root_dir)}",
            # BIND_IP is not loopback, so say explicitly that clients come
            # from elsewhere (the hub, through the bridge).
            "--ServerApp.allow_remote_access=True",
            # allow_origin stays at its default (same origin only). Every
            # request the hub forwards is token-authenticated in a header,
            # and jupyter_server skips its Origin check for those; the
            # hub proxy enforces a strict Origin/Host check itself (HTTP
            # unsafe methods and every WebSocket) before forwarding.
        ]
    )
    log_dir = str(PurePosixPath(log_path).parent)
    # A root broker submits with --uid, and the job inherits the hub's HOME
    # (/root), which the job uid cannot write: JupyterLab then fails writing
    # its runtime/kernel files under ~/.local. Give the job a private HOME it
    # owns, next to its log.
    job_home = str(PurePosixPath(log_dir) / "home")
    return (
        "#!/bin/bash\n"
        "set -u\n"
        f"mkdir -p -m 700 {q(log_dir)} && exec >>{q(log_path)} 2>&1\n"
        f"mkdir -p -m 700 {q(job_home)} && export HOME={q(job_home)}\n"
        'echo "scitex-hub jupyter: job ${SLURM_JOB_ID:-?} on $(hostname)'
        f' port {int(port)}"\n'
        f"export JUPYTER_TOKEN={q(token)}\n"
        f'if ! {py} -c "import jupyterlab, jupyterlab_code_formatter"; then\n'
        f'    echo "scitex-hub jupyter: PREFLIGHT FAILED: {cfg.python} cannot import'
        ' jupyterlab and jupyterlab_code_formatter"\n'
        "    exit 2\n"
        "fi\n"
        f"if ! {py} -m ruff --version && ! {q(str(PurePosixPath(cfg.python).parent / 'ruff'))}"
        " --version; then\n"
        f'    echo "scitex-hub jupyter: PREFLIGHT FAILED: ruff not found for {cfg.python}"\n'
        "    exit 3\n"
        "fi\n"
        f"exec {jupyter}\n"
    )


def build_sbatch_argv(
    cfg: JupyterSettings,
    *,
    service_id: str,
    root_dir: str,
    tags: SlurmTags,
    uid: int | None,
    gid: int | None,
    as_root: bool,
) -> list[str]:
    argv = [
        "sbatch",
        "--parsable",
        f"--job-name=scitex-jupyter-{service_id[:8]}",
        f"--nodelist={cfg.node}",
        "--nodes=1",
        "--ntasks=1",
        f"--cpus-per-task={cfg.cpus}",
        f"--mem={cfg.mem_gb}G",
        f"--time={cfg.time_minutes}",
        f"--chdir={root_dir}",
        "--output=/dev/null",
    ]
    if cfg.partition:
        argv.insert(2, f"--partition={cfg.partition}")
    return with_sbatch_identity(with_slurm_tags(argv, tags), uid, gid, as_root=as_root)


def submit(argv: list[str], script: str) -> str:
    """Run ``sbatch`` with the script on stdin; return the job id."""
    try:
        result = subprocess.run(
            argv,
            input=script,
            capture_output=True,
            text=True,
            timeout=SBATCH_TIMEOUT,
            env=user_process_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SubmitError(str(exc)) from exc
    job_id = result.stdout.strip().split(";", 1)[0]
    if result.returncode != 0 or not _JOB_ID_RE.match(job_id):
        raise SubmitError(
            (result.stderr or result.stdout).strip()[:500] or "no job id returned"
        )
    return job_id


def pick_port(cfg: JupyterSettings, project) -> int:
    """First free port in the range: not used by an active JupyterLab on the
    same node, nor by any row of this project (``unique_together``)."""
    used = set(
        ProjectService.objects.filter(
            service_type=SERVICE_TYPE, status__in=ACTIVE, config__node=cfg.node
        ).values_list("port", flat=True)
    )
    used |= set(
        ProjectService.objects.filter(project=project).values_list("port", flat=True)
    )
    for port in range(cfg.port_min, cfg.port_max + 1):
        if port not in used:
            return port
    raise ValidationError(
        f"JupyterLab capacity reached: no free port in {cfg.port_min}-{cfg.port_max}"
    )


def _check_limits(cfg: JupyterSettings, project) -> None:
    for service in ProjectService.objects.filter(project=project, status__in=ACTIVE):
        refresh_status(service, cfg)
    in_project = ProjectService.objects.filter(
        project=project, status__in=ACTIVE
    ).count()
    if in_project >= cfg.max_per_project:
        raise ValidationError(
            f"Service limit reached: at most {cfg.max_per_project} per project"
        )
    total = ProjectService.objects.filter(
        service_type=SERVICE_TYPE, status__in=ACTIVE
    ).count()
    if total >= cfg.max_total:
        raise ValidationError(
            "JupyterLab capacity reached: the maximum number of running "
            "JupyterLab sessions is in use; try again later"
        )


def start_jupyter(user, project, *, as_root: bool | None = None) -> ProjectService:
    """Submit a JupyterLab job for ``project`` (or return the active one).

    Raises ``ValidationError`` when JupyterLab is not configured, a limit is
    reached, or ``sbatch`` refuses; no row is left behind in those cases.
    """
    from apps.infra.spend_app.services import gate

    from ..compute_identity import get_or_allocate_compute_identity
    from ..workload_sessions import abandon_workload, begin_workload, bind_job

    cfg = load_settings()
    existing = active_service(project)
    if existing is not None:
        refresh_status(existing, cfg)
        if existing.status in ACTIVE:
            return existing
    gate.require_compute(user)  # raises gate.Refused (the view answers 402)
    _check_limits(cfg, project)

    as_root = broker_is_root() if as_root is None else as_root
    uid = gid = None
    if as_root:
        identity = get_or_allocate_compute_identity(user)
        uid, gid = identity.uid, identity.gid
    home, root_dir = host_dirs(user, project, as_root=as_root)
    port = pick_port(cfg, project)
    token = secrets.token_urlsafe(32)
    base_url = base_url_for(project)
    with transaction.atomic():
        service = ProjectService.objects.create(
            project=project,
            user=user,
            service_type=SERVICE_TYPE,
            port=port,
            status="starting",
        )
        log_path = str(
            home / ".cache" / "scitex-hub" / "jupyter" / f"{service.service_id}.log"
        )
        service.config = {
            "node": cfg.node,
            "bind_ip": cfg.bind_ip,
            "gateway_host": cfg.gateway_host,
            "port": port,
            "token": token,
            "base_url": base_url,
            "log_path": log_path,
        }
        service.save(update_fields=["config"])

    tags = SlurmTags.for_project(project.pk)
    row = begin_workload(
        user_id=user.pk,
        tags=tags,
        workload=WorkloadSession.WORKLOAD_SERVICE,
        extra_tags={"scitex.service": str(service.service_id)},
        cpus=cfg.cpus,
        memory_gb=cfg.mem_gb,
        max_seconds=cfg.time_minutes * 60,
        label=SERVICE_TYPE,
    )
    argv = build_sbatch_argv(
        cfg,
        service_id=str(service.service_id),
        root_dir=str(root_dir),
        tags=tags,
        uid=uid,
        gid=gid,
        as_root=as_root,
    )
    script = build_batch_script(
        cfg,
        port=port,
        base_url=base_url,
        root_dir=str(root_dir),
        token=token,
        log_path=log_path,
    )
    try:
        job_id = submit(argv, script)
    except SubmitError as exc:
        logger.error("JupyterLab sbatch failed for project %s: %s", project.pk, exc)
        abandon_workload(row)
        service.delete()
        raise ValidationError(f"JupyterLab could not be submitted to SLURM: {exc}")
    bind_job(row, job_id)
    service.config = {**service.config, "slurm_job_id": job_id}
    service.save(update_fields=["config"])
    logger.info(
        "JupyterLab %s submitted: job %s on %s port %s",
        service.service_id,
        job_id,
        cfg.node,
        port,
    )
    return service
