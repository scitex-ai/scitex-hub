# -*- coding: utf-8 -*-
# Timestamp: 2025-11-25 23:20:00
# Author: ywatanabe
# File: apps/console_app/job_api_views.py

"""
SLURM job management API views for SciTeX Hub.

Provides REST API endpoints for submitting and managing computational jobs
through SLURM and Apptainer containers.
"""

import json
import logging
import re
import subprocess
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from apps.infra.spend_app.services import gate
from apps.security import safe_log_field

from .models import WorkloadSession
from .services import SlurmManager
from .services.job_ownership import job_belongs_to_user
from .services.workload_sessions import close_workloads

logger = logging.getLogger(__name__)

# Lazy-load SLURM manager to avoid initialization errors
_slurm_manager = None


def get_slurm_manager():
    """Get or create SLURM manager instance."""
    global _slurm_manager
    if _slurm_manager is None:
        _slurm_manager = SlurmManager()
    return _slurm_manager


@login_required
@require_http_methods(["POST"])
def api_submit_job(request):
    """
    Submit a computational job to SLURM.

    POST /code/api/jobs/submit/
    Body: {
        "script_path": "/workspace/analysis.py",
        "job_name": "my_analysis",
        "cpus": 2,
        "memory_gb": 4,
        "time_limit": "01:00:00",
        "partition": "compute",
        "env_vars": {"DEBUG": "1"}
    }

    Returns:
        {
            "success": true,
            "job_id": 42,
            "partition": "compute",
            "message": "Job 42 submitted successfully"
        }

    Off unless ``settings.LEGACY_SLURM_SUBMIT_ENABLED``: this path submits
    without the per-user identity, so it answers 410 with a pointer to
    ``compute.jobs.create`` (``POST /api/v1/compute/jobs``).
    """
    if not getattr(settings, "LEGACY_SLURM_SUBMIT_ENABLED", False):
        return JsonResponse(
            {
                "success": False,
                "message": "This endpoint is retired. Submit jobs with "
                "compute.jobs.create (POST /api/v1/compute/jobs).",
                "operation": "compute.jobs.create",
            },
            status=410,
        )
    try:
        data = json.loads(request.body)

        partition = data.get("partition", "compute")
        cpus = int(data.get("cpus", 1))
        memory_gb = int(data.get("memory_gb", 4))
        time_limit = data.get("time_limit", "01:00:00")

        # Spend controls + the per-user SLURM quotas (config/settings/quotas.py
        # overridden by UserQuota), checked BEFORE anything reaches sbatch.
        from apps.workspace.console_app.views.terminal.config import (
            parse_time_limit_seconds,
        )

        time_limit_seconds = parse_time_limit_seconds(str(time_limit))
        try:
            gate.require_job(
                request.user,
                cpus=cpus,
                memory_gb=memory_gb,
                time_limit_seconds=time_limit_seconds,
                partition=partition,
            )
        except gate.Refused as exc:
            return gate.refusal_json(exc)

        # Get user workspace
        user_workspace = get_user_workspace(request.user)

        # Get container path from terminal config (respects env vars)
        from apps.workspace.console_app.views.terminal.config import (
            SLURM_CONTAINER_PATH,
        )

        container_path = Path(SLURM_CONTAINER_PATH)

        # SECURITY: the SLURM job NAME is the only ownership signal we have
        # (no DB record maps job_id -> user). The status/cancel/output
        # endpoints authorize via job_belongs_to_user, which keys on the
        # "scitex_<username>_" prefix. So every submitted job MUST carry that
        # prefix -- otherwise the owner is locked out of their OWN job and
        # api_user_jobs will not list it. The user-supplied label is
        # sanitized to a safe charset and length-capped before use.
        raw_label = data.get("job_name", "job")
        safe_label = re.sub(r"[^A-Za-z0-9._-]", "_", str(raw_label))[:64] or "job"
        job_name = f"scitex_{request.user.username}_{safe_label}"

        # Attribution: the job is tagged and recorded for this project. The
        # batch API runs in the user's workspace, so omitting the field
        # explicitly means "no project" (tagged project:none).
        try:
            project_id = resolve_job_project(request.user, data)
        except ValueError:
            return JsonResponse(
                {"success": False, "message": "Invalid project_id."}, status=400
            )
        except LookupError:
            return JsonResponse({"success": False, "message": "Not found"}, status=404)

        # Submit job
        result = get_slurm_manager().submit_job(
            user_id=str(request.user.id),
            script_path=Path(data.get("script_path")),
            container_path=container_path,
            workspace=user_workspace,
            job_name=job_name,
            partition=partition,
            cpus=cpus,
            memory_gb=memory_gb,
            time_limit=time_limit,
            env_vars=data.get("env_vars", {}),
            project_id=project_id,
        )

        if result["success"]:
            # submit_job recorded the launch (with its allocation, which
            # spend controls bill by) as one WorkloadSession row.
            logger.info(
                f"Job {result['job_id']} submitted for user {request.user.username}"
            )
        else:
            logger.error(
                f"Job submission failed for user {request.user.username}: {result['message']}"
            )

        return JsonResponse(result)

    except json.JSONDecodeError:
        return JsonResponse(
            {"success": False, "message": "Invalid JSON in request body"}, status=400
        )
    except Exception as e:
        logger.error(
            f"Job submission error for user {request.user.username}: {str(e)}",
            exc_info=True,
        )
        return JsonResponse(
            {"success": False, "message": "Unable to submit job."}, status=500
        )


@login_required
@require_http_methods(["GET"])
def api_job_status(request, job_id):
    """
    Get status of a SLURM job.

    GET /code/api/jobs/{safe_log_field(job_id)}/status/

    Returns:
        {
            "job_id": 42,
            "state": "RUNNING",
            "time_used": "0:05:23",
            "is_running": true,
            "is_pending": false,
            "is_completed": false
        }
    """
    try:
        job_id = int(job_id)
        # SECURITY (IDOR): only the owner may read a job's state. 404 (not
        # 403) so a job owned by someone else is indistinguishable from a
        # nonexistent one -- no existence disclosure.
        if not job_belongs_to_user(get_slurm_manager(), job_id, request.user.username):
            return JsonResponse({"success": False, "message": "Not found"}, status=404)
        status = get_slurm_manager().get_job_status(job_id)
        if status.get("is_completed"):
            # The job has ended: stop its allocation clock (provisional source).
            close_workloads(
                request.user,
                workload=WorkloadSession.WORKLOAD_JOB,
                reason=WorkloadSession.StopReason.COMPLETED,
                scheduler_job_id=str(job_id),
            )
        return JsonResponse(status)
    except Exception:
        logger.exception("Error getting job %s status", safe_log_field(job_id))
        return JsonResponse(
            {"success": False, "message": "Unable to process job request."}, status=500
        )


@login_required
@require_http_methods(["POST"])
def api_cancel_job(request, job_id):
    """
    Cancel a running SLURM job.

    POST /code/api/jobs/{safe_log_field(job_id)}/cancel/

    Returns:
        {
            "success": true,
            "message": "Job 42 cancelled"
        }
    """
    try:
        job_id = int(job_id)
        # SECURITY (IDOR): without this check any authenticated user could
        # cancel ANY user's job by numeric id. 404 (not 403) so a job owned
        # by someone else is indistinguishable from a nonexistent one.
        if not job_belongs_to_user(get_slurm_manager(), job_id, request.user.username):
            return JsonResponse({"success": False, "message": "Not found"}, status=404)
        # A successful cancel closes the job's row as a user stop.
        result = get_slurm_manager().cancel_job(job_id)
        if result["success"]:
            logger.info(
                f"Job {safe_log_field(job_id)} cancelled by user {request.user.username}"
            )
        return JsonResponse(result)
    except Exception:
        logger.exception("Error cancelling job %s", safe_log_field(job_id))
        return JsonResponse(
            {"success": False, "message": "Unable to process job request."}, status=500
        )


@login_required
@require_http_methods(["GET"])
def api_job_output(request, job_id):
    """
    Get output logs for a job.

    GET /code/api/jobs/{safe_log_field(job_id)}/output/?tail=100

    Returns:
        {
            "found": true,
            "stdout": "...",
            "stderr": "..."
        }
    """
    try:
        job_id = int(job_id)
        # SECURITY (IDOR): defense-in-depth. This endpoint is already
        # workspace-scoped (it only reads .../user_{id}/slurm_outputs/), so
        # it is not an active cross-tenant leak, but the ownership gate is
        # applied here too for consistency. 404 (not 403): no existence
        # disclosure.
        if not job_belongs_to_user(get_slurm_manager(), job_id, request.user.username):
            return JsonResponse({"success": False, "message": "Not found"}, status=404)
        tail_lines = int(request.GET.get("tail", 100))
        user_workspace = get_user_workspace(request.user)

        output = get_slurm_manager().get_job_output(
            job_id=job_id, workspace=user_workspace, tail_lines=tail_lines
        )

        return JsonResponse(output)
    except Exception:
        logger.exception("Error getting job %s output", safe_log_field(job_id))
        return JsonResponse(
            {"found": False, "message": "Unable to retrieve job output."}, status=500
        )


@login_required
@require_http_methods(["GET"])
def api_queue_status(request):
    """
    Get overall cluster/queue status.

    GET /code/api/jobs/queue/

    Returns:
        {
            "running": 5,
            "pending": 2,
            "total": 7,
            "cpu_allocation": "8/16/0/24"
        }
    """
    try:
        status = get_slurm_manager().get_queue_status()
        return JsonResponse(status)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        # No SLURM on this server, or it does not answer: not this page's fault.
        logger.warning("The job queue cannot be asked", exc_info=True)
        return JsonResponse(
            {
                "success": False,
                "message": _("The job queue cannot be reached right now."),
            },
            status=503,
        )
    except Exception as e:
        logger.error(f"Error getting queue status: {str(e)}", exc_info=True)
        return JsonResponse(
            {"success": False, "message": "Unable to process job request."}, status=500
        )


@login_required
@require_http_methods(["GET"])
def api_user_jobs(request):
    """
    Get list of jobs for current user.

    GET /code/api/jobs/?state=running

    Query params:
        - state: Filter by state (running/pending/all)
        - user: Filter by user (default: all users visible)

    Returns:
        {
            "success": true,
            "jobs": [
                {"job_id": 42, "state": "RUNNING", ...},
                {"job_id": 41, "state": "PENDING", ...}
            ],
            "running": 1,
            "pending": 1,
            "total": 2,
            "slurm_available": true
        }
    """
    try:
        slurm = get_slurm_manager()

        # Check if SLURM is available
        if not slurm.is_available():
            return JsonResponse(
                {
                    "success": True,
                    "jobs": [],
                    "running": 0,
                    "pending": 0,
                    "total": 0,
                    "slurm_available": False,
                    "message": "SLURM is not available on this system",
                }
            )

        # Get filter parameters
        state_filter = request.GET.get("state", "all")

        # Get all jobs from SLURM, then filter by current user's job name
        # Jobs run as root in Docker, so we filter by job name prefix
        result = slurm.list_jobs(state=state_filter)

        # Filter to only show jobs belonging to the current user
        # Matches both compute jobs (scitex_{user}_*) and terminal
        # allocations (scitex-hub-terminal-{user})
        username = request.user.username
        compute_prefix = f"scitex_{username}_"
        terminal_prefix = f"scitex-hub-terminal-{username}"

        def _is_user_job(job):
            name = job.get("name", "")
            return name.startswith(compute_prefix) or name.startswith(terminal_prefix)

        user_jobs = [j for j in result.get("jobs", []) if _is_user_job(j)]

        # Add type field for UI differentiation
        for job in user_jobs:
            name = job.get("name", "")
            job["type"] = (
                "terminal" if name.startswith("scitex-hub-terminal") else "compute"
            )

        running = sum(1 for j in user_jobs if j["state"] == "RUNNING")
        pending = sum(1 for j in user_jobs if j["state"] == "PENDING")
        result["jobs"] = user_jobs
        result["running"] = running
        result["pending"] = pending
        result["total"] = len(user_jobs)
        result["slurm_available"] = True

        return JsonResponse(result)

    except Exception as e:
        logger.error(f"Error getting user jobs: {str(e)}", exc_info=True)
        return JsonResponse(
            {
                "success": False,
                "jobs": [],
                "running": 0,
                "pending": 0,
                "total": 0,
                "slurm_available": False,
                "message": "Unable to retrieve jobs.",
            },
            status=500,
        )


def resolve_job_project(user, data: dict):
    """Return the project a submitted job is attributed to.

    ``project_id`` absent or null -> ``NO_PROJECT``. Otherwise it must be a
    positive JSON integer (ValueError) naming a project the user owns or
    collaborates on (LookupError; reported as 404, no existence disclosure).
    """
    from apps.infra.project_app.services.project_scope import accessible_projects

    from .services.slurm import NO_PROJECT

    raw = data.get("project_id")
    if raw is None:
        return NO_PROJECT
    if type(raw) is not int or raw < 1:
        raise ValueError("project_id must be a positive integer")
    if not accessible_projects(user).filter(pk=raw).exists():
        raise LookupError("project not accessible")
    return raw


def get_user_workspace(user):
    """
    Get workspace path for user.

    Args:
        user: Django User object

    Returns:
        Path: User workspace directory
    """
    # Check if user has a workspace in settings
    base_workspace = Path(
        getattr(settings, "USER_WORKSPACE_BASE", "/tmp/scitex_workspaces")
    )

    user_workspace = base_workspace / f"user_{user.id}"
    user_workspace.mkdir(parents=True, exist_ok=True)

    return user_workspace


# EOF
