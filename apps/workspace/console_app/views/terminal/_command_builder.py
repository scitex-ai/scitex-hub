# Timestamp: "2026-02-25"
# File: apps/console_app/views/terminal/_command_builder.py
"""
Shared Apptainer + SLURM command builder.

Delegates to ``scitex_container.apptainer`` for the actual command
construction, passing Django configuration as explicit parameters.
This module is the single integration point between Django config
and the scitex-container library.
"""

from pathlib import Path

from scitex_container.apptainer import (
    build_dev_pythonpath,
    build_exec_args,
    build_host_mount_binds,
    build_instance_start_script,
    build_sbatch_command,
    build_shell_in_allocation_command,
    build_srun_command,
    is_sandbox,
)

from apps.workspace.console_app.services.compute_user import (
    as_compute_user,
    with_sbatch_identity,
)
from apps.workspace.console_app.services.job_temp import (
    job_dir_mounts,
    with_job_temp,
)
from apps.workspace.console_app.services.slurm.tags import SlurmTags, with_slurm_tags

from .config import (
    DEV_REPOS,
    HOST_MOUNTS,
    HOST_TEXLIVE_PREFIX,
    SLURM_CPUS,
    SLURM_MEMORY_GB,
    SLURM_NODELIST,
    SLURM_PARTITION,
    SLURM_TIME_LIMIT,
)

# Re-export library functions that need no config wrapping
__all__ = [
    "is_sandbox",
    "build_dev_pythonpath",
    "build_host_mount_binds",
    "build_apptainer_args",
    "build_srun_command",
    "build_instance_start_script_cmd",
    "build_sbatch_cmd",
    "build_shell_in_allocation_cmd",
]


def build_apptainer_args(
    container_path: str,
    username: str,
    host_user_dir: Path,
    host_project_dir: Path,
    project_slug: str,
) -> list[str]:
    """Build ``apptainer exec`` args, injecting Django config automatically."""
    return build_exec_args(
        container_path=container_path,
        username=username,
        host_user_dir=host_user_dir,
        host_project_dir=host_project_dir,
        project_slug=project_slug,
        dev_repos=DEV_REPOS or None,
        host_mounts=HOST_MOUNTS or None,
        texlive_prefix=HOST_TEXLIVE_PREFIX,
    )


def build_srun_cmd(
    container_path: str,
    username: str,
    host_user_dir: Path,
    host_project_dir: Path,
    project_slug: str,
    screen_session: str = "scitex-0",
    *,
    tags: SlurmTags,
) -> list[str]:
    """Build ``srun`` + ``apptainer`` command, injecting Django config automatically.

    ``srun --pty`` creates its own job, so it carries the attribution ``tags``.
    """
    cmd = build_srun_command(
        container_path=container_path,
        username=username,
        host_user_dir=host_user_dir,
        host_project_dir=host_project_dir,
        project_slug=project_slug,
        dev_repos=DEV_REPOS or None,
        host_mounts=HOST_MOUNTS or None,
        texlive_prefix=HOST_TEXLIVE_PREFIX,
        slurm_partition=SLURM_PARTITION,
        slurm_time_limit=SLURM_TIME_LIMIT,
        slurm_cpus=SLURM_CPUS,
        slurm_memory_gb=SLURM_MEMORY_GB,
        screen_session=screen_session,
    )
    return with_slurm_tags(cmd, tags)


def build_instance_start_script_cmd(
    container_path: str,
    username: str,
    host_user_dir: Path,
    host_project_dir: Path,
    project_slug: str,
    instance_name: str,
    scratch_dir: Path | None = None,
    projects_dir: Path | None = None,
) -> str:
    """Build instance start script, injecting Django config automatically.

    Prepends a stale-instance cleanup step so that leftover instances
    from cancelled jobs or restarts don't block new allocations. With
    ``scratch_dir``, folders of that private per-job directory are bound at
    ``/scratch``, ``/tmp`` and ``/var/tmp``, and compiled Python is cached in
    the user's home (``services/job_temp``).
    With ``projects_dir`` (the Hub's folder of the user's projects, when the
    home is the private compute home), it is bound read-write at
    ``/home/<user>/proj``, so every own project is the Hub's own folder.
    """
    import shlex

    host_mounts = list(HOST_MOUNTS)
    if projects_dir is not None:
        host_mounts.append(
            {
                "host_path": str(projects_dir),
                "container_path": f"/home/{username}/proj",
                "mode": "rw",
            }
        )
    if scratch_dir is not None:
        host_mounts += job_dir_mounts(scratch_dir)
    script = build_instance_start_script(
        container_path=container_path,
        username=username,
        host_user_dir=host_user_dir,
        host_project_dir=host_project_dir,
        project_slug=project_slug,
        instance_name=instance_name,
        dev_repos=DEV_REPOS or None,
        host_mounts=host_mounts or None,
        texlive_prefix=HOST_TEXLIVE_PREFIX,
    )
    if scratch_dir is not None:
        script = with_job_temp(
            script,
            scratch_dir,
            home=host_user_dir,
            username=username,
            container_path=container_path,
            instance_name=instance_name,
        )

    # Inject stale-instance cleanup before "apptainer instance start"
    instance_quoted = shlex.quote(instance_name)
    cleanup = (
        f"# Stop stale instance if it exists from a previous allocation\n"
        f"if apptainer instance list 2>/dev/null | grep -q {instance_quoted}; then\n"
        f"    apptainer instance stop {instance_quoted} 2>/dev/null || true\n"
        f"    sleep 1\n"
        f"fi\n"
    )
    script = script.replace(
        "apptainer instance start",
        cleanup + "apptainer instance start",
        1,
    )
    return script


def build_sbatch_cmd(
    instance_name: str,
    script_path: str,
    username: str = "",
    project_slug: str = "",
    uid: int | None = None,
    gid: int | None = None,
    as_root: bool | None = None,
    *,
    tags: SlurmTags,
) -> list[str]:
    """Build ``sbatch`` command, injecting Django SLURM config automatically.

    With ``uid``/``gid`` and a root broker, the job is submitted as that user.
    ``tags`` puts the project and workload session on the job.
    """
    cmd = build_sbatch_command(
        instance_name=instance_name,
        script_path=script_path,
        slurm_partition=SLURM_PARTITION,
        slurm_time_limit=SLURM_TIME_LIMIT,
        slurm_cpus=SLURM_CPUS,
        slurm_memory_gb=SLURM_MEMORY_GB,
        username=username,
        project_slug=project_slug,
    )
    cmd = with_nodelist(cmd, SLURM_NODELIST)
    cmd = with_terminal_job_name(cmd, username)
    return with_sbatch_identity(with_slurm_tags(cmd, tags), uid, gid, as_root=as_root)


def with_terminal_job_name(cmd: list[str], username: str) -> list[str]:
    """Name the job exactly as ``find_existing_jobs`` looks for it.

    One shared allocation per user; the broker's attach, stop, delete and
    account-deletion paths find it by this name, so any other name leaves
    the job invisible to them.
    """
    if not username:
        return list(cmd)
    from apps.workspace.console_app.services.terminal_broker.slurm_health import (
        terminal_job_name,
    )

    name = f"--job-name={terminal_job_name(username)}"
    out, i, replaced = [], 0, False
    while i < len(cmd):
        arg = cmd[i]
        if arg == "--job-name" or arg == "-J":
            out.append(name)
            i += 2
            replaced = True
            continue
        if arg.startswith("--job-name="):
            out.append(name)
            replaced = True
        else:
            out.append(arg)
        i += 1
    if not replaced:
        out.insert(1, name)
    return out


def with_nodelist(cmd: list[str], nodelist: str) -> list[str]:
    """Insert ``--nodelist`` after ``sbatch`` when the deployment pins nodes."""
    if not nodelist.strip():
        return list(cmd)
    return [cmd[0], f"--nodelist={nodelist.strip()}", *cmd[1:]]


def build_shell_in_allocation_cmd(
    job_id: str,
    instance_name: str,
    username: str = "",
    project_slug: str = "",
    uid: int | None = None,
    gid: int | None = None,
    home: Path | None = None,
) -> list[str]:
    """Build ``srun --overlap`` command to attach shell inside existing allocation."""
    import inspect

    sig = inspect.signature(build_shell_in_allocation_command)
    kwargs = dict(job_id=job_id, instance_name=instance_name, username=username)
    if "project_slug" in sig.parameters:
        kwargs["project_slug"] = project_slug
    return as_compute_user(build_shell_in_allocation_command(**kwargs), uid, gid, home)


# EOF
