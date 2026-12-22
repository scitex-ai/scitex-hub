"""Run an allocation as its hub user instead of root (see services/compute_user).

The job runs as the user's compute uid with the private compute home as its
HOME (apptainer keeps its instance state there). Its projects are NOT in that
home: they are the Hub's own folders, ``SLURM_USER_DATA_ROOT/<user>/proj``,
bound at ``/home/<user>/proj`` so every file a tool writes in the Workspace is
the file the Hub reads and serves (``file_changes.in_user_home``,
``container_run.container_project_dirs``). Run12 on dev (2026-12-22) showed
what a project folder inside the private home does: a figure "saved" at the
project's root landed in ``<compute home>/proj/<slug>``, which the Hub never
sees.
"""

from __future__ import annotations

import logging
from pathlib import Path

from ..compute_user import (
    broker_is_root,
    compute_home,
    foreign_user_data_binds,
    job_scratch_dir,
    validate_posix_username,
)

logger = logging.getLogger(__name__)


def hub_projects_dir(username: str) -> Path:
    """The Hub's folder of *username*'s own projects, as the compute host sees it."""
    from apps.workspace.console_app.views.terminal.config import SLURM_USER_DATA_ROOT

    return Path(SLURM_USER_DATA_ROOT) / validate_posix_username(username) / "proj"


def adopt_compute_identity(alloc) -> None:
    """Give a root broker's allocation the user's uid/gid, home and scratch.

    The compute account is provisioned here on first use (and re-verified on
    every start): a uid the host gives to anyone else stops the start.
    A non-root broker cannot submit as another user, so it keeps the
    legacy paths it was handed. The project stays the Hub's own folder
    (:func:`hub_projects_dir`), never a copy under the private home.
    """
    if alloc.uid is None and not broker_is_root():
        return
    from ..compute_account import ensure_compute_account
    from ..compute_identity import compute_identity_for_username

    identity = compute_identity_for_username(alloc.username)
    if alloc.uid is not None and (alloc.uid, alloc.gid) != (identity.uid, identity.gid):
        raise RuntimeError(f"allocation uid {alloc.uid} is not {alloc.username}'s")
    ensure_compute_account(identity)
    alloc.uid, alloc.gid = identity.uid, identity.gid
    use_compute_paths(alloc)


def use_compute_paths(alloc) -> None:
    """The paths of *alloc*, whose ``uid`` is its compute uid: the private
    compute home as HOME, the Hub's own folder as the project, a job scratch."""
    alloc.host_user_dir = compute_home(alloc.uid)
    alloc.host_projects_dir = hub_projects_dir(alloc.username)
    alloc.host_project_dir = alloc.host_projects_dir / alloc.project_slug
    alloc.scratch_dir = job_scratch_dir(alloc.username, alloc.allocation_id)


def foreign_bind_error(alloc, script: str) -> str:
    if alloc.uid is None:
        return ""
    from apps.workspace.console_app.views.terminal.config import SLURM_USER_DATA_ROOT

    foreign = foreign_user_data_binds(
        script, alloc.uid, alloc.username, Path(SLURM_USER_DATA_ROOT)
    )
    if not foreign:
        return ""
    return f"Refusing to start: binds outside {alloc.username}'s home: {foreign}"


def instance_script(alloc) -> str:
    """The sbatch script that starts *alloc*'s instance (after
    :func:`adopt_compute_identity`).

    With a compute identity the Hub's projects folder is bound at
    ``/home/<user>/proj`` (the instance serves every own project, whichever
    one it was started for); HOME is the private compute home. Only the
    empty mount points inside that home are created (apptainer binds onto
    existing directories); nothing is created in the Hub's folder. Raises
    ``RuntimeError`` for a bind of another user's data.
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
