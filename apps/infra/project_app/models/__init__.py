"""
Project App Models
Central export point for all project-related models

Following Django organization best practices:
- Models are split into domain-specific modules
- All models are exported from this __init__.py for backward compatibility
- Existing imports like `from apps.infra.project_app.models import Project` continue to work
"""

# Repository models (Project, ProjectMembership - split from core)
# Core models
from .core import ProjectPermission

# Issue models
from .issues import (
    Issue,
    IssueAssignment,
    IssueComment,
    IssueEvent,
    IssueLabel,
    IssueMilestone,
    IssueTemplate,
)

# Keys found in a project's files (told once, answered once)
from .key_finding import KeyFinding

# Virus scan of project files
from .file_scan import FileFinding, FileScan

# Pull Request models
from .project_copy import ProjectCopy
from .slug_history import ProjectSlugHistory

# Collaboration models (Watch, Star, Fork, Invitation)
from .projects import (
    ProjectFork,
    ProjectInvitation,
    GuestInvite,
    GuestAccessEvent,
    ProjectStar,
    ProjectWatch,
)
from .pull_requests import (
    PullRequest,
    PullRequestComment,
    PullRequestCommit,
    PullRequestEvent,
    PullRequestLabel,
    PullRequestReview,
)

# Remote project models
from .remote import (
    RemoteCredential,
    RemoteProjectConfig,
    TripProjectConfig,
)
from .repository import (
    Project,
    ProjectMembership,
)
from .store_tenant import (
    ProjectStoreScope,
    ProjectStoreTenant,
)

# Workflow models (CI/CD workflows)
from .workflows import (
    Workflow,
    WorkflowArtifact,
    WorkflowJob,
    WorkflowRun,
    WorkflowSecret,
    WorkflowStep,
)

# Explicit exports for clarity
__all__ = [
    # Core models
    "Project",
    "ProjectMembership",
    "ProjectPermission",
    # Clew store provisioning
    "ProjectStoreScope",
    "ProjectStoreTenant",
    # Remote project models
    "RemoteCredential",
    "RemoteProjectConfig",
    "TripProjectConfig",
    # Collaboration models
    "ProjectWatch",
    "ProjectStar",
    "ProjectFork",
    "ProjectCopy",
    "ProjectSlugHistory",
    "KeyFinding",

    # Virus scan of project files
    "FileFinding",
    "FileScan",
    "ProjectInvitation",
    "GuestInvite",
    "GuestAccessEvent",
    # Issue models
    "Issue",
    "IssueComment",
    "IssueLabel",
    "IssueMilestone",
    "IssueAssignment",
    "IssueEvent",
    "IssueTemplate",
    # Pull Request models
    "PullRequest",
    "PullRequestReview",
    "PullRequestComment",
    "PullRequestCommit",
    "PullRequestLabel",
    "PullRequestEvent",
    # Workflow models
    "Workflow",
    "WorkflowRun",
    "WorkflowJob",
    "WorkflowStep",
    "WorkflowSecret",
    "WorkflowArtifact",
]
