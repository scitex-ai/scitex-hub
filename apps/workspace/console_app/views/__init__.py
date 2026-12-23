#!/usr/bin/env python3
"""
Views package for SciTeX-Code application.
Exports all views for backward compatibility.

Organized into logical modules:
- navigation_views: Basic navigation and landing pages
- job_views: Job lists and status
- notebook_views: Jupyter notebook management
- analysis_views: Data analysis interface
- environment_views: Environment management
- workflow_views: Research workflow management
- visualization_views: Data visualization pipeline
- workspace_views: Default workspace views
- project_views: Project-specific views
- api_views: REST API endpoints (separate package)
- service_api_views: Service API endpoints
"""

# Navigation and landing pages
from .navigation_views import (
    index,
    features,
    pricing,
    editor,
)

# Job management
from .job_views import (
    jobs,
    job_detail,
    job_status,
    get_job_progress,
)

# Notebook management
from .notebook_views import (
    notebooks,
    notebook_detail,
    create_notebook,
)

# Analysis interface
from .analysis_views import (
    analysis,
    templates,
)

# Environment management
from .environment_views import (
    environments,
    create_environment,
    environment_detail,
)

# Workflow management
from .workflow_views import (
    workflows,
    create_workflow,
    workflow_detail,
)

# Visualization pipeline
from .visualization_views import (
    visualizations,
    generate_visualization,
    process_data_visualization,
    create_research_report,
)

# Workspace views
from .workspace_views import (
    user_default_workspace,
)

# Project views
from .project_views import (
    project_code,
)

__all__ = [
    # Navigation views
    "index",
    "features",
    "pricing",
    "editor",
    # Job views
    "jobs",
    "job_detail",
    "job_status",
    "get_job_progress",
    # Notebook views
    "notebooks",
    "notebook_detail",
    "create_notebook",
    # Analysis views
    "analysis",
    "templates",
    # Environment views
    "environments",
    "create_environment",
    "environment_detail",
    # Workflow views
    "workflows",
    "create_workflow",
    "workflow_detail",
    # Visualization views
    "visualizations",
    "generate_visualization",
    "process_data_visualization",
    "create_research_report",
    # Workspace views
    "user_default_workspace",
    # Project views
    "project_code",
]
