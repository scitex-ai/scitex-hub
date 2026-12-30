#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Console App Page URLs

- The console itself and the default workspace page
- Former pages with a successor, which lead there
- Former pages without one, which say so (410)
"""

from django.urls import path
from django.views.generic import RedirectView

from apps.infra.workspace_app.views import workspace_shell

from .. import default_workspace_views
from ..views.retired_execution import retired_execution

# Kept addresses and names without a function: (route, name).
_RETIRED = [
    ("features/", "features"),
    ("execute/", "execute_code"),
    ("analysis/", "analysis"),
    ("analysis/run/", "run_analysis"),
    ("templates/", "templates"),
    ("jobs/", "jobs"),
    ("jobs/<uuid:job_id>/", "job_detail"),
    ("jobs/<uuid:job_id>/status/", "job_status"),
    ("notebooks/", "notebooks"),
    ("notebooks/<uuid:notebook_id>/", "notebook_detail"),
    ("notebooks/create/", "create_notebook"),
    ("notebooks/<uuid:notebook_id>/execute/", "execute_notebook"),
    ("environments/", "environments"),
    ("environments/create/", "create_environment"),
    ("environments/<str:env_id>/", "environment_detail"),
    ("environments/<str:env_id>/setup/", "setup_environment"),
    ("environments/<str:env_id>/execute/", "execute_in_environment"),
    ("workflows/", "workflows"),
    ("workflows/create/", "create_workflow"),
    ("workflows/<str:workflow_id>/", "workflow_detail"),
    ("workflows/<str:workflow_id>/execute/", "execute_workflow"),
    ("visualizations/", "visualizations"),
    ("visualizations/generate/", "generate_visualization"),
    ("visualizations/process/", "process_data_visualization"),
    ("reports/create/", "create_research_report"),
]

urlpatterns = [
    # Default workspace for logged-in users without project
    path(
        "workspace/",
        default_workspace_views.user_default_workspace,
        name="user_default_workspace",
    ),
    # Console index — workspace shell with the console module active
    # (same pattern as public_projects_app). The old RedirectView to /writer/
    # sent the launcher's Console tile to the Writer app (nav-404 batch #1).
    path("", workspace_shell, {"module": "console"}, name="index"),
    path(
        "pricing/",
        RedirectView.as_view(pattern_name="public_app:pricing"),
        name="pricing",
    ),
    path(
        "editor/", RedirectView.as_view(pattern_name="console_app:index"), name="editor"
    ),
    *[path(route, retired_execution, name=name) for route, name in _RETIRED],
]

# EOF
