"""Run an allocation as its hub user instead of root (see services/compute_user).

The job runs as the owner's compute uid with the private compute home as its
HOME (apptainer keeps its instance state there). Its projects are NOT in that
home: they are the Hub's own folders, the owner's ``<data folder>/proj`` (a
person's ``SLURM_USER_DATA_ROOT/<user>``, an organisation's
``SLURM_ORG_DATA_ROOT/<org>``), bound at ``/home/<owner>/proj`` so every file
a tool writes in the Workspace is the file the Hub reads and serves
(``file_changes.in_user_home``, ``container_run.container_project_dirs``).
Run12 on dev (2026-12-22) showed what a project folder inside the private
home does: a figure "saved" at the project's root landed in
``<compute home>/proj/<slug>``, which the Hub never sees.

A root broker also gives the owner's data folder to the compute uid's group
(``services.user_data_access``, operator ruling uid 3522 1a) on every
adoption, so the job can read and write it and no other compute uid can.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from ..compute_user import (
    broker_is_root,
    compute_home,
    foreign_user_data_binds,
    job_scratch_dir,
)
from ..user_data_access import OwnerHomes, compute_data_roots

logger = logging.getLogger(__name__)


def adopt_compute_identity(alloc) -> None:
    """Give a root broker's allocation the owner's uid/gid, home and scratch.

    The compute account is provisioned here on first use (and re-verified on
    every start): a uid the host gives to anyone else stops the start. The
    owner's data folder (:func:`user_data_access.owner_homes`: an
    organisation's service account has its organisation's) is then given to
    the compute group (:func:`secure_data_folder`). A non-root broker cannot
    submit as another user, so it keeps the legacy paths it was handed.
    The project stays the Hub's own folder, never a copy under the private
    home.
    """
    if alloc.uid is None and not broker_is_root():
        return
    from ..compute_account import ensure_compute_account
    from ..compute_identity import compute_identity_for_username
    from ..user_data_access import owner_homes

    identity = compute_identity_for_username(alloc.username)
    if alloc.uid is not None and (alloc.uid, alloc.gid) != (identity.uid, identity.gid):
        raise RuntimeError(f"allocation uid {alloc.uid} is not {alloc.username}'s")
    ensure_compute_account(identity)
    alloc.uid, alloc.gid = identity.uid, identity.gid
    homes = owner_homes(alloc.username)
    if broker_is_root():
        secure_data_folder(homes, identity.uid, identity.gid)
    use_compute_paths(alloc, homes)


def secure_data_folder(homes: OwnerHomes, uid: int, gid: int) -> None:
    """Repair *homes*' folder for compute uid *uid* (idempotent; see
    ``user_data_access``). A folder that cannot be secured stops the start:
    the job would otherwise fail on every file the Hub wrote."""
    from ..user_data_access import secure_owner_home

    began = time.monotonic()
    try:
        report = secure_owner_home(homes.hub, uid, gid)
    except OSError as exc:
        raise RuntimeError(
            f"{homes.username}'s data folder {homes.hub} cannot be given to "
            f"compute uid {uid}: {exc}"
        ) from exc
    logger.info(
        "data folder for uid %d: %s in %.1fs",
        uid,
        report.summary(),
        time.monotonic() - began,
    )
    for rel, why in report.skipped_examples:
        logger.warning("data folder %s: left %s alone: %s", homes.hub, rel, why)


def use_compute_paths(alloc, homes: OwnerHomes) -> None:
    """The paths of *alloc*, whose ``uid`` is its compute uid: the private
    compute home as HOME, the owner's Hub folder (*homes*) as the projects,
    a job scratch."""
    alloc.host_user_dir = compute_home(alloc.uid)
    alloc.owner_data_dir = homes.compute
    alloc.host_projects_dir = homes.compute / "proj"
    alloc.host_project_dir = alloc.host_projects_dir / alloc.project_slug
    alloc.scratch_dir = job_scratch_dir(alloc.username, alloc.allocation_id)


def foreign_bind_error(alloc, script: str) -> str:
    if alloc.uid is None:
        return ""
    foreign = foreign_user_data_binds(
        script,
        alloc.uid,
        own=getattr(alloc, "owner_data_dir", None),
        data_roots=compute_data_roots(),
    )
    if not foreign:
        return ""
    return f"Refusing to start: binds outside {alloc.username}'s home: {foreign}"


def instance_script(alloc) -> str:
    """The sbatch script that starts *alloc*'s instance (after
    :func:`adopt_compute_identity`).

    With a compute identity the owner's projects folder is bound at
    ``/home/<owner>/proj`` (the instance serves every project of the owner,
    whichever one it was started for); HOME is the private compute home.
    Only the empty mount points inside that home are created (apptainer
    binds onto existing directories); nothing is created in the Hub's
    folder. Raises ``RuntimeError`` for a bind of another owner's data.
    """
    from apps.workspace.console_app.views.terminal._command_builder import (
        build_instance_start_script_cmd,
    )

    script = build_instance_start_script_cmd(
        container_path=alloc.container_path,
        username=alloc.username,
        host_user_dir=alloc.host_user_dir,
        host_project_dir=alloc.host_project_dir,
        project_slug=alloc.project_slug,
        instance_name=alloc.instance_name,
        scratch_dir=alloc.scratch_dir,
        projects_dir=getattr(alloc, "host_projects_dir", None),
    )
    bind_error = foreign_bind_error(alloc, script)
    if bind_error:
        raise RuntimeError(bind_error)
    if alloc.uid is None:
        return script
    from ..compute_user import wrap_script_with_dirs

    home = Path(alloc.host_user_dir)
    mount_points = [home / "proj" / alloc.project_slug]
    return wrap_script_with_dirs(script, mount_points, home=home)
