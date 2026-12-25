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
    "max_cpus_per_job": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_CPUS_PER_JOB", 4),
    "max_runtime_hours": get_int("SCITEX_HUB_QUOTA_SLURM_MAX_RUNTIME_HOURS", 24),
    # Partitions
    "default_partition": get_str("SCITEX_HUB_QUOTA_SLURM_DEFAULT_PARTITION", "compute"),
    "allowed_partitions": get_list(
        "SCITEX_HUB_QUOTA_SLURM_ALLOWED_PARTITIONS", "compute"
    ),
    # Interactive terminal: THE values the terminal's sbatch uses
    # (apps/workspace/console_app/views/terminal/config.py reads them here).
    # The SCITEX_HUB_SLURM_INTERACTIVE_* names win over the legacy
    # SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_* ones.
    "interactive_partition": get_str(
        "SCITEX_HUB_SLURM_INTERACTIVE_PARTITION",
        get_str("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_PARTITION", "compute"),
    ),
    # Pin interactive allocations to these node(s) (sbatch --nodelist), for a
    # cluster whose user storage or compute accounts exist only on some nodes
    # (the JupyterLab helper's ``node`` is the same idea). Empty: any node.
    "interactive_nodelist": get_str("SCITEX_HUB_SLURM_INTERACTIVE_NODELIST", ""),
    "interactive_time_limit": get_str(
        "SCITEX_HUB_SLURM_INTERACTIVE_TIME_LIMIT",
        get_str("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_TIME_LIMIT", "04:00:00"),
    ),
    "interactive_cpus": get_int(
        "SCITEX_HUB_SLURM_INTERACTIVE_CPUS",
        get_int("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_CPUS", 2),
    ),
    "interactive_memory_gb": get_int(
        "SCITEX_HUB_SLURM_INTERACTIVE_MEMORY_GB",
        get_int("SCITEX_HUB_QUOTA_SLURM_INTERACTIVE_MEMORY_GB", 4),
    ),
    # Writer full-manuscript compile (runs in the user's allocation)
    "compile_max_seconds": get_int("SCITEX_HUB_QUOTA_COMPILE_MAX_SECONDS", 900),
    "max_concurrent_compiles": get_int("SCITEX_HUB_QUOTA_MAX_CONCURRENT_COMPILES", 1),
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

# The Free plan's storage: 16 GB (operator decision 2026-12-04); a paid plan has
# its own in pricing.json (quotas_of_the_plan below). ENFORCED by
# apps/infra/spend_app/services/gate.py at every write boundary, measured by
# apps/infra/spend_app/services/storage_scan.py, and shown on every plan page
# through apps/infra/public_app/plan_facts.py — never restate the number.
STORAGE_QUOTAS = {
    "total_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_TOTAL_GB", 16),
    "project_max_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_PROJECT_MAX_GB", 10),
    "file_upload_mb": get_int("SCITEX_HUB_QUOTA_STORAGE_FILE_UPLOAD_MB", 100),
    "temp_gb": get_int("SCITEX_HUB_QUOTA_STORAGE_TEMP_GB", 5),
    # One ZIP of a public project for somebody without an account.
    "public_archive_gb": get_int("SCITEX_HUB_QUOTA_PUBLIC_ARCHIVE_GB", 1),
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
# Abuse rate limits (per client / per address; not per-user overridable)
# =============================================================================
# One place for the request-rate caps that were literals in their modules.
# Each module reads its value here (docs/ops/free-usage-caps.md lists them all
# with where they are enforced). The /api/v1 tier buckets stay in
# settings_api_tier.py, which scitex-sdk reads by name.


def _limit(prefix: str, requests: int, window: int = 60) -> dict:
    return {
        "requests": get_int(f"SCITEX_HUB_RATE_{prefix}_REQUESTS", requests),
        "window": get_int(f"SCITEX_HUB_RATE_{prefix}_WINDOW_SECONDS", window),
    }


ABUSE_LIMITS = {
    # apps/workspace/scholar_app/middleware/rate_limit.py (@rate_limit)
    "tiers": {
        "anonymous": _limit("ANONYMOUS", 30),
        "authenticated": _limit("AUTHENTICATED", 100),
        "api_key_basic": _limit("API_KEY_BASIC", 500),
        "api_key_premium": _limit("API_KEY_PREMIUM", 2000),
    },
    "endpoints": {
        "api_search_unified": _limit("SEARCH_UNIFIED", 60),
        "api_search_crossref": _limit("SEARCH_CROSSREF", 30),
        "api_search_semantic": _limit("SEARCH_SEMANTIC", 20),
        "account_token_mint": _limit("TOKEN_MINT", 5),
        "api_me": _limit("API_ME", 120),
        "api_header_search": _limit("HEADER_SEARCH", 120),
        # The pages a visitor opens without an account. Opening the paper takes
        # ten requests, and a class or an institute shares one address.
        "public_live_paper": _limit("PUBLIC_LIVE_PAPER", 300),
        "public_guided_demo": _limit("PUBLIC_GUIDED_DEMO", 60),
        # apps/infra/project_app/views/projects/archive.py: a whole project
        # as one ZIP, for everybody who may see the project.
        "project_archive": _limit("PROJECT_ARCHIVE", 10),
    },
    # apps/infra/auth_app/pending_signup.py: verification-mail resends per
    # address per pending-signup window.
    "signup_resends_per_window": get_int("SCITEX_HUB_RATE_SIGNUP_RESENDS", 4),
    # The shortest time between two of them (a second press sends nothing).
    "signup_resend_wait_seconds": get_int("SCITEX_HUB_RATE_SIGNUP_RESEND_WAIT", 60),
    # apps/infra/accounts_app/auth.py: failed API-key presentations per client
    # address per window, before every key from it is refused unchecked.
    "failed_key_limit": get_int("SCITEX_HUB_RATE_FAILED_KEY_LIMIT", 30),
    "failed_key_window_seconds": get_int(
        "SCITEX_HUB_RATE_FAILED_KEY_WINDOW_SECONDS", 15 * 60
    ),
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


def quotas_of_the_plan(user) -> dict:
    """The quotas before any exception for this person: the defaults, with the
    storage their paid plan includes (pricing.json). A fresh copy each time."""
    quotas = copy.deepcopy(DEFAULT_USER_QUOTAS)
    if user is not None:
        from apps.infra.spend_app.services.catalog import paid_storage_gb

        quotas["storage"]["total_gb"] = max(
            int(quotas["storage"]["total_gb"]), paid_storage_gb(user)
        )
    return quotas


def get_user_quotas(user) -> dict:
    """
    Get quotas for a specific user.

    An exception for this person (database) goes first, then what their
    plan includes, then the default quotas from environment.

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
    return quotas_of_the_plan(user)
