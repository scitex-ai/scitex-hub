"""
Project App Celery Tasks

Every task module must be imported here: Celery's autodiscovery imports only
``apps.infra.project_app.tasks`` (this package). A sibling ``tasks.py`` module
is shadowed by the package and never imported, which is how the two remote
mount tasks went unregistered (tests/apps/project_app/test_celery_task_registry.py).
"""

from .act_tasks import tell_owner_of_act
from .file_scan_tasks import scan_project_files
from .guest_tasks import expire_guest_access
from .key_tasks import look_for_keys, tell_owner_of_keys, tell_owners_of_keys
from .remote_mount_tasks import (
    auto_unmount_inactive_remote_projects,
    cleanup_stale_mounts,
)
from .start_over_tasks import delete_expired_start_overs
from .workflow_tasks import (
    execute_workflow_job,
    execute_workflow_run,
    execute_workflow_step,
)

__all__ = [
    "auto_unmount_inactive_remote_projects",
    "cleanup_stale_mounts",
    "delete_expired_start_overs",
    "expire_guest_access",
    "look_for_keys",
    "tell_owner_of_act",
    "tell_owner_of_keys",
    "tell_owners_of_keys",
    "execute_workflow_run",
    "execute_workflow_job",
    "execute_workflow_step",
    "scan_project_files",
]

# EOF
