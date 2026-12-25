#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from django.urls import path

from . import feedback, views

app_name = "workspace_app"

urlpatterns = [
    # Workspace shell root (SPA default: writer)
    path("", views.workspace_shell, name="shell"),
    # AJAX content endpoint — must come before <str:module>/ catch-all
    path(
        "content/<str:module>/", views.workspace_module_content, name="module_content"
    ),
    # The page inside the frame of a person's app (apps_app user_app_page)
    path(
        "user-app/<str:module>/", views.user_app_page_view, name="user_app_page"
    ),
    # The user's computing environment — must come before <str:module>/ catch-all
    path("dashboard/", views.workspace_dashboard, name="dashboard"),
    path("start/", views.start_workspace, name="start"),
    path("stop/", views.stop_workspace, name="stop"),
    path("delete/", views.delete_workspace, name="delete"),
    path("api/status/", views.workspace_status_api, name="status_api"),
    path("api/exec/", views.exec_command, name="exec"),
    # nginx auth_request target for the SSH-over-WebSocket bridge (/ws/ssh/).
    # Not under api/: it is an nginx subrequest answering 204/401, not part of
    # the Hub API surface (config/api_surface.py).
    path(
        "ssh-bridge/authorize/",
        views.ssh_bridge_authorize,
        name="ssh_bridge_authorize",
    ),
    path("feedback/", feedback.feedback, name="feedback"),
    # SPA module entry (e.g. /workspace/writer/, /workspace/scholar/)
    # Must be last to avoid shadowing the routes above
    path("<str:module>/", views.workspace_shell, name="shell_module"),
]

# EOF
