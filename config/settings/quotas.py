"""
Resource Quota Settings for SciTeX Hub.

Loads quota configurations from environment variables.
These can be overridden per-user in the database.
"""

import copy
import os


def get_int(key: str, default: int) -> int:
    """Get integer from environment variable."""
    return int(os.environ.get(key, default))


def get_float(key: str, default: float) -> float:
    """Get float from environment variable."""
    return float(os.environ.get(key, default))


def get_str(key: str, default: str) -> str:
    """Get string from environment variable."""
    return os.environ.get(key, default)


def get_list(key: str, default: str) -> list:
    """Get comma-separated list from environment variable."""
    return os.environ.get(key, default).split(",")


# =============================================================================
# SLURM Job Quotas (Heavy Compute)
# =============================================================================

SLURM_QUOTAS = {
    # Job limits
    "max_concurrent_jobs": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_CONCURRENT_JOBS", 4),
    "max_queued_jobs": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_QUEUED_JOBS", 10),
    # Resource limits
    "max_cpu_hours_daily": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_CPU_HOURS_DAILY", 24),
    "max_cpu_hours_monthly": get_int(
        "SCITEX_HUB_QUOTA_SLURM_MAX_CPU_HOURS_MONTHLY", 500
    ),
    "max_memory_gb_per_job": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_MEMORY_GB_PER_JOB", 8),
    "max_runtime_hours": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_RUNTIME_HOURS", 24),
    # Partitions
    "default_partition": get_str("SCITEX_HUB_QUOTA_SLURM_DEFAULT_PARTITION", "compute"),
    "allowed_partitions": get_list(
        "SCITEX_HUB_QUOTA_SLURM_ALLOWED_PARTITIONS", "compute"
    ),
    # Interactive terminal
    "interactive_partition": get_str(
        "SCITEX_HUB_SLURM_INTERACTIVE_PARTITION",
        get_str("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_PARTITION", "compute"),
    ),
    "interactive_time_limit": get_str(
        "SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_TIME_LIMIT", "04:00:00"
    ),
    "interactive_cpus": get_int("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_CPUS", 2),
    "interactive_memory_gb": get_int("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_MEMORY_GB", 8),
}


# =============================================================================
# Celery Rate Limits (Async I/O Tasks)
# =============================================================================

CELERY_QUOTAS = {
    # Rate limits (per minute/hour)
    "ai_calls_per_minute": get_int("SCITEX_HUB_QUOTA_CELERY_AI_CALLS_PER_MINUTE", 10),
    "search_per_minute": get_int("SCITEX_HUB_QUOTA_CELERY_SEARCH_PER_MINUTE", 30),
    "compute_per_minute": get_int("SCITEX_HUB_QUOTA_CELERY_COMPUTE_PER_MINUTE", 20),
    "pdf_per_hour": get_int("SCITEX_HUB_QUOTA_CELERY_PDF_PER_HOUR", 100),
    # Task limits
    "max_task_runtime": get_int("SCITEX_HUB_QUOTA_CELERY_MAX_TASK_RUNTIME", 600),
}


# =============================================================================
# Storage Quotas
# =============================================================================

# The Free plan's storage: 16 GB (operator decision 2026-12-04). ENFORCED by
# apps/infra/spend_app/services/gate.py at every write boundary, measured by
# apps/infra/spend_app/services/storage_scan.py, and shown on every plan page
# through apps/infra/public_app/plan_facts.py — never restate the number.
STORAGE_QUOTAS = {
    "total_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB", 16),
    "project_max_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_PROJECT_MAX_GB", 10),
    "file_upload_mb": get_int("SCITEX_HUB_QUOTA_STORAGE_FILE_UPLOAD_MB", 100),
    "temp_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_TEMP_GB", 5),
}

# Directories under a user's workspace root (data/users/<username>/) that the
# PLATFORM fills, not the user: the Apptainer/Singularity caches of the shared
# images. They never count against the user's storage quota. Symlinks are never
# followed and hard links count once (storage_scan.tree_bytes).
STORAGE_PLATFORM_OWNED_DIRS = (
    ".singularity/cache",
    ".apptainer/cache",
)

# Accounts above a LOWERED quota are never cut off or cleaned up: the
# ``grandfather_storage`` command records their current size as a grandfathered
# allowance (console_app.UserQuota.storage_grandfathered_gb) until this many
# days from the change. Past it they can still read, download and delete; only
# growth is refused while they are over. Nothing is ever deleted automatically.
STORAGE_GRACE_DAYS = get_int("SCITEX_HUB_QUOTA_STORAGE_GRACE_DAYS", 90)


# =============================================================================
# Project & Collaboration Quotas
# =============================================================================

PROJECT_QUOTAS = {
    "max_projects": get_int("SCITEX_HUB_QUOTA_MAX_PROJECTS", 50),
    "max_collaborators_per_project": get_int(
        "SCITEX_HUB_QUOTA_MAX_COLLABORATORS_PER_PROJECT", 20
    ),
    "max_api_keys": get_int("SCITEX_HUB_QUOTA_MAX_API_KEYS", 10),
}


# =============================================================================
# HTTP & WebSocket Quotas
# =============================================================================

HTTP_QUOTAS = {
    "requests_per_minute": get_int("SCITEX_HUB_QUOTA_HTTP_REQUESTS_PER_MINUTE", 120),
    "websocket_connections": get_int("SCITEX_HUB_QUOTA_WEBSOCKET_CONNECTIONS", 10),
}


# =============================================================================
# Combined Default Quotas (for new users)
# =============================================================================

DEFAULT_USER_QUOTAS = {
    "slurm": SLURM_QUOTAS,
    "celery": CELERY_QUOTAS,
    "storage": STORAGE_QUOTAS,
    "project": PROJECT_QUOTAS,
    "http": HTTP_QUOTAS,
}


def get_user_quotas(user) -> dict:
    """
    Get quotas for a specific user.

    First checks for per-user overrides in database,
    then falls back to default quotas from environment.

    Args:
        user: Django User instance

    Returns:
        dict: User's effective quotas
    """
    # Per-user overrides live in console_app.UserQuota (admin-editable). A
    # DEEP copy: the nested dicts are module globals, and a shallow copy let
    # one user's override leak into every later user's defaults.
    from apps.workspace.console_app.models import UserQuota

    row = UserQuota.objects.filter(user=user).first() if user is not None else None
    if row is not None:
        return row.get_effective_quotas()
    return copy.deepcopy(DEFAULT_USER_QUOTAS)
