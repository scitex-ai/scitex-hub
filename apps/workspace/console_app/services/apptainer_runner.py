#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Apptainer sandbox runner.

Primary path: reuse the user's existing SLURM allocation via ``srun --overlap``.
This is simpler, safer, and faster — no new container startup, proper resource
accounting, and runs inside the user's already-active Apptainer instance.

Fallback path: local ``apptainer exec`` when no allocation is active, or when
the caller asks not to attach (a project outside the user's home).
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from apps.workspace.console_app.services.user_process_env import user_process_env

logger = logging.getLogger(__name__)

#: Where :func:`build_apptainer_exec_cmd` binds the project.
LOCAL_PROJECT_ROOT = "/workspace"

#: HOME in :func:`build_apptainer_exec_cmd`'s container: its private,
#: writable ``/tmp`` (``--contain``), which exists without a ``mkdir``.
LOCAL_HOME = "/tmp"

#: A command, or a function of the project's root inside the container that
#: returns one (for a command that names a path in the project).
InnerCmd = Union[List[str], Callable[[str], List[str]]]


def container_project_root(username: str, project_dir: Path, job_ids: List[str]) -> str:
    """Where the project is inside the container that runs for *job_ids*.

    With a job, the allocation's instance: it mounts the user's home
    (``data/users/<user>``) at ``/home/<user>``, so the project folder
    ``<slug>`` is ``/home/<user>/proj/<slug>``
    (``scitex_container.apptainer.build_exec_args``). That holds only for a
    project in the user's home, the only one a caller attaches for
    (``file_changes.in_user_home``). Without a job, the local
    ``apptainer exec``, which binds the project at :data:`LOCAL_PROJECT_ROOT`.
    """
    if job_ids:
        return f"/home/{username}/proj/{Path(project_dir).name}"
    return LOCAL_PROJECT_ROOT


def resolve_inner_cmd(
    username: str, inner_cmd: InnerCmd, project_dir: Path, job_ids: List[str]
) -> List[str]:
    """*inner_cmd* as run for *job_ids*: a callable gets the project's root."""
    if callable(inner_cmd):
        return list(inner_cmd(container_project_root(username, project_dir, job_ids)))
    return inner_cmd


def _get_container_path() -> str:
    from apps.workspace.console_app.views.terminal.config import BASE_CONTAINER_PATH

    return BASE_CONTAINER_PATH


def user_container_override(username: str) -> str:
    """The user's own ``UserProfile.apptainer_container_path``, or ``""``."""
    try:
        from django.contrib.auth import get_user_model

        User = get_user_model()
        user = User.objects.select_related("profile").get(username=username)
        return str(getattr(user.profile, "apptainer_container_path", "") or "")
    except Exception:
        return ""


def get_container_for_user(username: str) -> str:
    """Return the Apptainer container path for a user.

    Resolution order (first non-empty wins):
    1. User's ``UserProfile.apptainer_container_path``
    2. Shared default from ``BASE_CONTAINER_PATH``

    A project's own image is ``agent_environment.project_image``.
    """
    return user_container_override(username) or _get_container_path()


#: The ``WorkloadSession.tags`` key holding the image an allocation started on.
ALLOCATION_IMAGE_TAG = "scitex.image"

#: Jobs whose missing image record was already logged (log once per job).
_UNRECORDED_LOGGED: set = set()


def current_allocation_image() -> str:
    """The image an allocation started now runs, as the Hub sees it.

    The instance is started from the shared image, never a profile override
    or a kept older version: ``environment.start`` and ``broker_spawn`` pass
    ``SLURM_CONTAINER_PATH``, the compute nodes' side of
    ``SINGULARITY_IMAGE_PATH`` (``current-sandbox``). This is the latter,
    resolved, so a later move of the link does not change it.
    """
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
    )

    return str(configured_image_path().resolve())


def recorded_allocation_image(job_id: str) -> Optional[str]:
    """The image recorded when the allocation of *job_id* started, or ``None``.

    ``None`` for a job without a row or without the record (started before
    the record was kept, or outside the Hub).
    """
    from apps.workspace.console_app.models import WorkloadSession

    row = (
        WorkloadSession.objects.filter(
            workload=WorkloadSession.WORKLOAD_TERMINAL,
            scheduler=WorkloadSession.SCHEDULER_SLURM,
            scheduler_job_id=str(job_id),
        )
        .order_by("-started_at")
        .first()
    )
    image = (row.tags or {}).get(ALLOCATION_IMAGE_TAG) if row is not None else None
    return str(image) if image else None


def allocation_runs(
    container_path: str,
    username: str,
    *,
    find_jobs: Optional[Callable[[str], List[str]]] = None,
) -> bool:
    """Whether the allocation a run of *username* would attach to runs *container_path*.

    That is the first of the user's jobs (as :func:`run_in_user_allocation`
    picks it; ``find_jobs`` is ``Allocation.find_existing_jobs`` by
    default). Its image is the one recorded when it started
    (:func:`recorded_allocation_image`): the shared image may have moved
    since, while the instance still runs the old one. A job without a
    record, and no job at all (an allocation started later starts on it),
    fall back to where the shared image points now
    (:func:`current_allocation_image`). Paths compare resolved. A caller
    attaches only when this holds, else it runs the local ``apptainer
    exec`` of *container_path*.
    """
    try:
        if find_jobs is None:
            from apps.workspace.console_app.services.terminal_broker.allocation import (
                Allocation,
            )

            find_jobs = Allocation.find_existing_jobs
        job_ids = find_jobs(username)
        job_id = job_ids[0] if job_ids else None
        running = recorded_allocation_image(job_id) if job_id else None
        if running is None:
            if job_id and job_id not in _UNRECORDED_LOGGED:
                _UNRECORDED_LOGGED.add(job_id)
                logger.info(
                    "[apptainer_runner] job %s has no recorded image; "
                    "comparing with the current shared image",
                    job_id,
                )
            running = current_allocation_image()
        return Path(container_path).resolve() == Path(running).resolve()
    except Exception as exc:  # Unknown: the local exec of the image is safe.
        logger.warning(
            "[apptainer_runner] could not tell the allocation's image: %s", exc
        )
        return False


def _instance_name(username: str) -> str:
    return f"scitex-{username}"


def _run_streaming_cmd(
    cmd: List[str],
    cwd: Path,
    timeout: int,
    log_callback: Optional[Callable[[str], None]],
) -> Dict[str, Any]:
    """Run cmd, stream stdout line-by-line, enforce timeout. Internal helper."""
    logger.info("[apptainer_runner] %s", " ".join(cmd))
    start = time.time()
    stdout_lines: List[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(cwd),
            env=user_process_env(),
            # Its own process group, so the deadline kills the children too:
            # apptainer and srun run the command in child processes that hold
            # stdout open after the parent dies.
            start_new_session=True,
        )

        # The deadline must not depend on output: a process that prints
        # nothing (or stops printing) would otherwise block the read loop
        # forever. The timer kills it, which closes stdout and ends the loop.
        timed_out = threading.Event()

        def _kill_on_deadline() -> None:
            timed_out.set()
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        timer = threading.Timer(timeout, _kill_on_deadline)
        timer.daemon = True
        timer.start()
        try:
            for raw_line in proc.stdout:
                line = raw_line.rstrip()
                stdout_lines.append(line)
                if log_callback:
                    log_callback(line)
            proc.wait()
        finally:
            timer.cancel()

        if timed_out.is_set():
            msg = f"Timed out after {timeout}s"
            if log_callback:
                log_callback(f"[ERROR] {msg}")
            return {
                "stdout": "\n".join(stdout_lines),
                "stderr": msg,
                "returncode": -1,
                "execution_time": time.time() - start,
                "success": False,
            }

        return {
            "stdout": "\n".join(stdout_lines),
            "stderr": "",
            "returncode": proc.returncode,
            "execution_time": time.time() - start,
            "success": proc.returncode == 0,
        }

    except FileNotFoundError as exc:
        msg = f"Command not found: {exc}"
        logger.error("[apptainer_runner] %s", msg)
        if log_callback:
            log_callback(f"[ERROR] {msg}")
        return {
            "stdout": "",
            "stderr": msg,
            "returncode": -1,
            "execution_time": time.time() - start,
            "success": False,
        }
    except Exception as exc:
        msg = str(exc)
        logger.error("[apptainer_runner] error: %s", msg, exc_info=True)
        return {
            "stdout": "",
            "stderr": msg,
            "returncode": -1,
            "execution_time": time.time() - start,
            "success": False,
        }


def run_in_user_allocation(
    username: str,
    inner_cmd: InnerCmd,
    project_dir: Path,
    timeout: int = 300,
    log_callback: Optional[Callable[[str], None]] = None,
    *,
    attach: bool = True,
    container_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run ``inner_cmd`` in the user's SLURM allocation (preferred path).

    If the user has an active terminal session (sbatch job), attaches to it
    via ``srun --overlap`` — no new container startup, proper resource limits.

    Falls back to local ``apptainer exec`` if no allocation is active, or
    when ``attach`` is False.

    Args:
        username: Django username (used to find SLURM job and instance).
        inner_cmd: Command to run inside the container, or a function of
            the project's root there (:func:`container_project_root`), which
            depends on whether a job is found, returning it.
        project_dir: Host path of the project directory (for fallback bind).
        timeout: Hard timeout in seconds.
        log_callback: Called with each output line as it arrives.
        attach: Whether to attach to the user's allocation. False always
            takes the local ``apptainer exec``, which binds ``project_dir``
            at ``/workspace``: the allocation's instance mounts only the
            user's home, where a project the user does not own is absent.
        container_path: The image of the local ``apptainer exec`` (the
            project's, ``agent_environment.project_image``); default the
            user's container. Attaching runs the instance's own image, so a
            caller attaches only when that is the same one
            (:func:`allocation_runs`).
    """
    job_ids: List[str] = []
    if attach:
        from apps.workspace.console_app.services.terminal_broker.allocation import (
            Allocation,
        )

        job_ids = Allocation.find_existing_jobs(username)
    cmd = allocation_cmd(
        username, inner_cmd, project_dir, job_ids, container_path=container_path
    )
    return _run_streaming_cmd(cmd, project_dir, timeout, log_callback)


def allocation_cmd(
    username: str,
    inner_cmd: InnerCmd,
    project_dir: Path,
    job_ids: List[str],
    *,
    container_path: Optional[str] = None,
) -> List[str]:
    """The command :func:`run_in_user_allocation` runs, for *job_ids*.

    The first job's instance via ``srun --overlap``; with no job, the local
    ``apptainer exec`` of :func:`build_apptainer_exec_cmd` in
    *container_path* (default: the user's container). A callable
    *inner_cmd* is given the project's root in that
    container (:func:`resolve_inner_cmd`).
    """
    inner_cmd = resolve_inner_cmd(username, inner_cmd, project_dir, job_ids)
    if job_ids:
        job_id = job_ids[0]
        instance = _instance_name(username)
        logger.info(
            "[apptainer_runner] reusing allocation job=%s instance=%s for %s",
            job_id,
            instance,
            username,
        )
        return [
            "srun",
            "--overlap",
            f"--jobid={job_id}",
            "apptainer",
            "instance",
            "exec",
            instance,
            *inner_cmd,
        ]
    logger.info(
        "[apptainer_runner] no allocation used for %s — using local apptainer exec",
        username,
    )
    return build_apptainer_exec_cmd(
        inner_cmd,
        project_dir,
        container_path=container_path or get_container_for_user(username),
    )


def build_apptainer_exec_cmd(
    inner_cmd: List[str],
    project_dir: Path,
    extra_binds: Optional[List[str]] = None,
    env_vars: Optional[Dict[str, str]] = None,
    container_path: Optional[str] = None,
) -> List[str]:
    """Build a local ``apptainer exec`` command (fallback when no SLURM allocation).

    The host home is never bound (``--no-home``): the user's personal
    config is deliberately not visible to these runs (a collaborator's,
    an organisation's, a remote project). HOME is :data:`LOCAL_HOME`
    instead, so tools that write under ``~`` (scitex, matplotlib,
    fontconfig, TeX caches) work; with ``--no-home``, ``--home`` only sets
    it and binds nothing. Apptainer refuses ``--env HOME=...``, so a
    caller's ``env_vars["HOME"]`` becomes ``--home`` and wins. The working
    directory is the project (:data:`LOCAL_PROJECT_ROOT`).

    Args:
        container_path: Override the container to use. Defaults to shared container.
    """
    container = container_path or _get_container_path()
    # Existing callers select configured SIF files or sandbox directories on
    # the execution host. This validates native argument syntax, not image
    # provenance or site admission; remote image URIs are outside that contract.
    if (
        not isinstance(container, str)
        or not Path(container).is_absolute()
        or any(ord(character) < 32 or ord(character) == 127 for character in container)
    ):
        raise ValueError("Container image must be an absolute native path")
    env_vars = dict(env_vars or {})
    home = env_vars.pop("HOME", LOCAL_HOME)
    cmd = [
        "apptainer",
        "exec",
        "--contain",
        "--cleanenv",
        "--no-home",
        "--home",
        home,
        "--pwd",
        LOCAL_PROJECT_ROOT,
        "--bind",
        f"{project_dir}:{LOCAL_PROJECT_ROOT}:rw",
    ]
    for bind in extra_binds or []:
        cmd.extend(["--bind", bind])
    for key, val in env_vars.items():
        cmd.extend(["--env", f"{key}={val}"])
    cmd.extend(["--", container])
    cmd.extend(inner_cmd)
    return cmd


def run_in_apptainer(
    inner_cmd: List[str],
    project_dir: Path,
    timeout: int = 300,
    log_callback: Optional[Callable[[str], None]] = None,
    extra_binds: Optional[List[str]] = None,
    env_vars: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Local apptainer exec (used by dev_app_runner when no username available)."""
    cmd = build_apptainer_exec_cmd(inner_cmd, project_dir, extra_binds, env_vars)
    return _run_streaming_cmd(cmd, project_dir, timeout, log_callback)


# EOF
