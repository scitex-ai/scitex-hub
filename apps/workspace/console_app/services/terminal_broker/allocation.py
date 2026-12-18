"""Shared SLURM allocation — exactly one sbatch job per user.

Multiple terminal shells attach via ``srun --overlap --jobid=X``.
Before submitting sbatch, checks squeue for existing jobs to avoid duplicates.
"""

import enum
import logging
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Optional

from apps.workspace.console_app.services.user_process_env import user_process_env

from . import _alloc_workload as workload
from . import _retiring

logger = logging.getLogger(__name__)

# How long to wait for sbatch job to start running
# A job may pend briefly while SLURM frees what a just-released job held.
SBATCH_STARTUP_TIMEOUT = 120  # seconds
SBATCH_SUBMIT_TIMEOUT = 30  # seconds
SQUEUE_POLL_INTERVAL = 1.0  # seconds
# After job is RUNNING, poll for apptainer instance readiness
INSTANCE_VERIFY_TIMEOUT = 30  # seconds
INSTANCE_VERIFY_INTERVAL = 2.0  # seconds

# Shared script directory: Docker writes here, SLURM reads from host path
# Docker path: /app/data/.cache/alloc-scripts/
# Host path: derived from SLURM_USER_DATA_ROOT (e.g., .../data/users -> .../data/.cache/...)
_DOCKER_SCRIPT_DIR = Path("/app/data/.cache/alloc-scripts")
_HOST_SCRIPT_DIR: Optional[Path] = None


def _get_host_script_dir() -> Path:
    """Get host-side script directory, derived from SLURM_USER_DATA_ROOT."""
    global _HOST_SCRIPT_DIR
    if _HOST_SCRIPT_DIR is None:
        from apps.workspace.console_app.views.terminal.config import (
            SLURM_USER_DATA_ROOT,
        )

        # SLURM_USER_DATA_ROOT is e.g. /home/.../scitex-hub/data/users
        # We want /home/.../scitex-hub/data/.cache/alloc-scripts
        _HOST_SCRIPT_DIR = SLURM_USER_DATA_ROOT.parent / ".cache" / "alloc-scripts"
    return _HOST_SCRIPT_DIR


class AllocationState(enum.Enum):
    STARTING = "starting"
    READY = "ready"
    STOPPING = "stopping"
    DEAD = "dead"


class Allocation:
    """Manages one sbatch allocation (SLURM job + apptainer instance).

    Lifecycle:
        1. start() — writes instance start script, submits via sbatch,
           polls squeue until RUNNING, verifies instance is ready.
        2. get_shell_command() — returns srun --overlap command for new shells.
        3. stop() — stops instance, cancels job.
    """

    # Job name format: matches build_sbatch_command() in scitex_container
    # Pattern: scitex_{username}_{project_slug}
    JOB_NAME_PREFIX = "scitex-hub-terminal"

    def __init__(
        self,
        username: str,
        project_slug: str,
        container_path: str,
        host_user_dir: Path,
        host_project_dir: Path,
        time_limit_seconds: int = 14400,
        uid: Optional[int] = None,
        gid: Optional[int] = None,
        script_dir: Path = _DOCKER_SCRIPT_DIR,
    ):
        self.allocation_id = str(uuid.uuid4())
        self.script_dir = script_dir  # Docker-side dir sbatch reads scripts from
        self.uid = uid
        self.gid = gid
        self.scratch_dir: Optional[Path] = None
        self.username = username
        self.project_slug = project_slug
        self.container_path = container_path
        self.host_user_dir = host_user_dir
        self.host_project_dir = host_project_dir
        self.time_limit_seconds = time_limit_seconds
        from .slurm_health import instance_name_for

        self.instance_name = instance_name_for(username)
        self.job_id: Optional[str] = None
        self.state = AllocationState.DEAD
        self.shell_count: int = 0
        self._script_path: Optional[str] = None
        self.started_at: Optional[float] = None
        self.last_error: str = ""
        self.workload_row = None  # WorkloadSession (see _alloc_workload)
        self._sbatch_sent = False  # a submission may exist even without a reply

    @staticmethod
    def cleanup_stale_jobs() -> int:
        """Cancel stale jobs and recover stuck nodes. Delegates to slurm_health."""
        from .slurm_health import cleanup_stale_jobs

        return cleanup_stale_jobs()

    @staticmethod
    def find_existing_jobs(username: str) -> list[str]:
        """Query squeue for existing terminal jobs for this user."""
        from .slurm_health import find_existing_jobs

        return find_existing_jobs(username)

    def attach_to_existing(self, job_id: str) -> bool:
        """Attach to an existing SLURM job instead of submitting new sbatch.

        Returns True if the job is RUNNING and instance is ready.
        """
        self.state = AllocationState.STARTING
        self.job_id = job_id
        try:
            from ._alloc_identity import adopt_compute_identity

            adopt_compute_identity(self)
        except Exception as e:
            self.last_error = f"Compute identity unavailable: {e}"
            self.state = AllocationState.DEAD
            return False
        workload.adopt_existing(self)
        logger.info(
            f"Allocation {self.allocation_id[:8]}: attaching to "
            f"existing job {job_id} for {self.username}"
        )

        # Check job is RUNNING (not just PENDING)
        try:
            result = subprocess.run(
                ["squeue", "--job", job_id, "--noheader", "--format=%T"],
                capture_output=True,
                text=True,
                timeout=5,
                env=user_process_env(),
            )
            state = result.stdout.strip()
            if state == "PENDING":
                if not self._wait_for_running():
                    if not self.last_error:
                        self.last_error = (
                            f"Existing job {job_id} did not become RUNNING "
                            f"within {SBATCH_STARTUP_TIMEOUT}s"
                        )
                    self.state = AllocationState.DEAD
                    return False
            elif state != "RUNNING":
                self.last_error = f"Existing job {job_id} in unexpected state: {state}"
                logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
                self.state = AllocationState.DEAD
                return False
        except Exception as e:
            self.last_error = f"Failed to check job status: {e}"
            logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
            self.state = AllocationState.DEAD
            return False

        # Verify apptainer instance is ready
        if not self._wait_for_instance():
            if not self.last_error:
                self.last_error = (
                    f"Container not ready in existing job {job_id} "
                    f"within {INSTANCE_VERIFY_TIMEOUT}s"
                )
            logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
            self.state = AllocationState.DEAD
            return False

        self.state = AllocationState.READY
        self.started_at = time.time()
        logger.info(
            f"Allocation {self.allocation_id[:8]}: attached to existing "
            f"job={job_id}, instance={self.instance_name}"
        )
        return True

    def start(self) -> bool:
        """Submit sbatch job and wait for allocation + instance to be ready.

        Returns True on success, False on failure.
        """
        self.state = AllocationState.STARTING
        try:
            # 0. Pre-flight: ensure SLURM node is ready
            from .slurm_health import ensure_node_ready

            ready, node_err = ensure_node_ready()
            if not ready:
                self.last_error = node_err
                logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
                self.state = AllocationState.DEAD
                return False

            # 1. Generate instance start script
            from apps.workspace.console_app.views.terminal._command_builder import (
                build_instance_start_script_cmd,
                build_sbatch_cmd,
            )

            from ._alloc_identity import adopt_compute_identity, foreign_bind_error

            adopt_compute_identity(self)
            script_content = build_instance_start_script_cmd(
                container_path=self.container_path,
                username=self.username,
                host_user_dir=self.host_user_dir,
                host_project_dir=self.host_project_dir,
                project_slug=self.project_slug,
                instance_name=self.instance_name,
                scratch_dir=self.scratch_dir,
            )
            bind_error = foreign_bind_error(self, script_content)
            if bind_error:
                raise RuntimeError(bind_error)
            if self.uid is not None:
                from ..compute_user import wrap_script_with_dirs

                script_content = wrap_script_with_dirs(
                    script_content, [self.host_project_dir], home=self.host_user_dir
                )

            # 2. Write script to shared volume (accessible by both Docker and host)
            # Docker writes here; sbatch reads from here (Docker path).
            # Script CONTENT uses host paths (for apptainer on compute node).
            self.script_dir.mkdir(parents=True, exist_ok=True)
            script_name = f"scitex-alloc-{self.allocation_id[:8]}.sh"
            docker_script_path = self.script_dir / script_name
            docker_script_path.write_text(script_content)
            docker_script_path.chmod(0o755)
            self._script_path = str(docker_script_path)

            # 3. Record the launch, then sbatch the Docker path with its tags
            tags = workload.begin(self)
            sbatch_cmd = build_sbatch_cmd(
                instance_name=self.instance_name,
                script_path=str(docker_script_path),
                username=self.username,
                project_slug=self.project_slug,
                uid=self.uid,
                gid=self.gid,
                tags=tags,
            )
            logger.info(
                f"Allocation {self.allocation_id[:8]}: submitting sbatch "
                f"for {self.username}/{self.project_slug} "
                f"(script: {docker_script_path})"
            )
            self._sbatch_sent = True
            result = subprocess.run(
                sbatch_cmd,
                capture_output=True,
                text=True,
                # slurmctld answers slowly while it tears down a cancelled
                # job; a client timeout does not withdraw the submission.
                timeout=SBATCH_SUBMIT_TIMEOUT,
                env=user_process_env(username=self.username),
            )
            if result.returncode != 0 or not result.stdout.strip():
                self.last_error = (
                    f"sbatch failed (rc={result.returncode}): "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )
                logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
                workload.abandon(self)
                self.state = AllocationState.DEAD
                return False

            self.job_id = result.stdout.strip()
            workload.bind_job(self)
            logger.info(
                f"Allocation {self.allocation_id[:8]}: sbatch submitted, "
                f"job_id={self.job_id}"
            )

            # 4. Poll squeue until RUNNING
            if not self._wait_for_running():
                if not self.last_error:
                    self.last_error = (
                        f"SLURM job {self.job_id} did not start within "
                        f"{SBATCH_STARTUP_TIMEOUT}s (resources may be unavailable)"
                    )
                logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
                self._cancel_job()
                self.state = AllocationState.DEAD
                return False

            # 5. Verify apptainer instance is ready via srun --overlap
            if not self._wait_for_instance():
                if not self.last_error:
                    self.last_error = (
                        f"Container not ready within {INSTANCE_VERIFY_TIMEOUT}s "
                        f"after job {self.job_id} started"
                    )
                logger.error(f"Allocation {self.allocation_id[:8]}: {self.last_error}")
                self._cancel_job()
                self.state = AllocationState.DEAD
                return False

            self.state = AllocationState.READY
            self.started_at = time.time()
            logger.info(
                f"Allocation {self.allocation_id[:8]}: READY "
                f"(job={self.job_id}, instance={self.instance_name})"
            )
            return True

        except Exception as e:
            self.last_error = f"Startup error: {e}"
            logger.error(
                f"Allocation {self.allocation_id[:8]}: {self.last_error}",
                exc_info=True,
            )
            # A job submitted before the failure must not keep running; if
            # sbatch timed out after SLURM accepted it, find it by name.
            if not self.job_id and self._sbatch_sent:
                self._cancel_unbound_jobs()
            self._cancel_job()
            self.state = AllocationState.DEAD
            return False

    def stop(self):
        """Stop the allocation by cancelling the SLURM job.

        Cancelling the job kills the sbatch script, which stops the
        apptainer instance keep-alive loop, causing the instance to exit.
        """
        self.state = AllocationState.STOPPING
        try:
            self._cancel_job()
        finally:
            self.state = AllocationState.DEAD
            self._cleanup_script()
            logger.info(f"Allocation {self.allocation_id[:8]}: stopped")

    def get_shell_command(self, project_slug: str = "") -> list[str]:
        """Return srun --overlap command for attaching a new shell."""
        from apps.workspace.console_app.views.terminal._command_builder import (
            build_shell_in_allocation_cmd,
        )

        return build_shell_in_allocation_cmd(
            job_id=self.job_id,
            instance_name=self.instance_name,
            username=self.username,
            project_slug=project_slug or self.project_slug,
            uid=self.uid,
            gid=self.gid,
            home=self.host_user_dir if self.uid is not None else None,
        )

    def check_alive(self) -> bool:
        """Check if the SLURM job is still running."""
        if not self.job_id:
            return False
        try:
            result = subprocess.run(
                ["squeue", "--job", self.job_id, "--noheader", "--format=%T"],
                capture_output=True,
                text=True,
                timeout=5,
                env=user_process_env(),
            )
            state = result.stdout.strip()
            return state in ("RUNNING", "PENDING")
        except Exception:
            return False

    def increment_shells(self):
        self.shell_count += 1

    def decrement_shells(self):
        self.shell_count = max(0, self.shell_count - 1)

    def get_remaining_seconds(self) -> Optional[int]:
        """Return seconds remaining in this allocation, or None if unknown."""
        if self.started_at is None or self.state != AllocationState.READY:
            return None
        elapsed = time.time() - self.started_at
        remaining = self.time_limit_seconds - int(elapsed)
        return max(0, remaining)

    def get_failure_reason(self) -> str:
        """Query sacct for the failure reason of this job."""
        from ._diagnostics import sacct_failure_reason

        return sacct_failure_reason(self.job_id)

    @staticmethod
    def _format_failure_reason(state: str, reason: str) -> str:
        """Map SLURM job state/reason to a human-readable message."""
        from ._diagnostics import format_failure_reason

        return format_failure_reason(state, reason)

    def _wait_for_instance(self) -> bool:
        """Poll via srun --overlap until the apptainer instance is ready."""
        from ..compute_user import as_compute_user
        from ._diagnostics import collect_instance_timeout_diagnostics

        deadline = time.time() + INSTANCE_VERIFY_TIMEOUT
        logger.info(
            f"Allocation {self.allocation_id[:8]}: "
            f"verifying instance {self.instance_name} (timeout={INSTANCE_VERIFY_TIMEOUT}s)"
        )
        last_srun_stderr = ""
        while time.time() < deadline:
            try:
                # apptainer instances are per-uid; list as the job's owner.
                result = subprocess.run(
                    as_compute_user(
                        [
                            "srun",
                            "--overlap",
                            f"--jobid={self.job_id}",
                            "apptainer",
                            "instance",
                            "list",
                        ],
                        self.uid,
                        self.gid,
                        self.host_user_dir if self.uid is not None else None,
                    ),
                    capture_output=True,
                    text=True,
                    env=user_process_env(username=self.username),
                    timeout=10,
                )
                if result.stderr.strip():
                    last_srun_stderr = result.stderr.strip()
                if self.instance_name in result.stdout:
                    logger.info(
                        f"Allocation {self.allocation_id[:8]}: "
                        f"instance {self.instance_name} verified ready"
                    )
                    return True
            except Exception:
                pass
            if _retiring.job_has_ended(self.job_id):
                return False
            time.sleep(INSTANCE_VERIFY_INTERVAL)

        # Timed out — collect diagnostics to explain why
        reason = collect_instance_timeout_diagnostics(
            job_id=self.job_id,
            last_srun_stderr=last_srun_stderr,
            alloc_id_prefix=self.allocation_id[:8],
        )
        self.last_error = (
            f"Container not ready within {INSTANCE_VERIFY_TIMEOUT}s: {reason}"
        )
        return False

    def _wait_for_running(self) -> bool:
        """Poll squeue until job state is RUNNING."""
        from ._diagnostics import collect_pending_reason

        deadline = time.time() + SBATCH_STARTUP_TIMEOUT
        last_state = ""
        while time.time() < deadline:
            try:
                result = subprocess.run(
                    [
                        "squeue",
                        "--job",
                        self.job_id,
                        "--noheader",
                        "--format=%T",
                    ],
                    capture_output=True,
                    text=True,
                    env=user_process_env(username=self.username),
                    timeout=5,
                )
                state = result.stdout.strip()
                if state:
                    last_state = state
                if state == "RUNNING":
                    return True
                # An empty answer means gone only when squeue succeeded; a
                # slow controller's error is "unknown", so keep polling.
                if (not state and result.returncode == 0) or state in (
                    "FAILED",
                    "CANCELLED",
                    "TIMEOUT",
                ):
                    return False
            except Exception:
                pass
            time.sleep(SQUEUE_POLL_INTERVAL)

        # Timed out in PENDING — get the reason from squeue
        pending_reason = collect_pending_reason(
            job_id=self.job_id,
            alloc_id_prefix=self.allocation_id[:8],
        )
        self.last_error = (
            f"SLURM job {self.job_id} still {last_state or 'PENDING'} "
            f"after {SBATCH_STARTUP_TIMEOUT}s: {pending_reason}"
        )
        return False

    def _cancel_job(self):
        """Cancel the SLURM job and close its WorkloadSession row. The job is
        retiring until SLURM releases it; a start meanwhile waits for it."""
        if self.job_id:
            _retiring.cancel(self.username, self.job_id)
        workload.record_ended(self)

    def _cancel_unbound_jobs(self):
        """A lost sbatch reply: SLURM may accept the submission after the
        client gave up, so cancel whatever job of this user appears."""
        cancelled = _retiring.sweep_unbound(self.username)
        if cancelled:
            logger.warning(
                f"Allocation {self.allocation_id[:8]}: cancelled untracked job(s) {cancelled}"
            )

    def _cleanup_script(self):
        """Remove the temporary script file."""
        if self._script_path and os.path.exists(self._script_path):
            try:
                os.unlink(self._script_path)
            except OSError:
                pass


# EOF
