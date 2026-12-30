"""Addresses for the workflow pages, which the site itself does not route.

``apps/infra/project_app/urls/workflows.py`` is empty, so no visitor reaches
these views. The tests mount them in front of the site's own URLs.
"""

from django.urls import include, path

from apps.infra.project_app.urls import urlpatterns as project_patterns
from config.urls import urlpatterns as site_patterns


def with_workflow_pages(actions_list, views):
    """The site's URLs, with the workflow views of ``views`` in the project's."""
    at = "<slug:slug>/actions/"
    one = at + "workflows/<int:workflow_id>/"
    pages = [
        path(at, actions_list, name="actions_list"),
        path(at + "new/", views.workflow_create, name="workflow_create"),
        path(one, views.workflow_detail, name="workflow_detail"),
        path(one + "edit/", views.workflow_edit, name="workflow_edit"),
        path(one + "delete/", views.workflow_delete, name="workflow_delete"),
        path(one + "trigger/", views.workflow_trigger, name="workflow_trigger"),
        path(
            one + "toggle/",
            views.workflow_enable_disable,
            name="workflow_enable_disable",
        ),
        path(
            at + "runs/<int:run_id>/",
            views.workflow_run_detail,
            name="workflow_run_detail",
        ),
    ]
    project = (pages + project_patterns, "project_app")
    return [path("<str:username>/", include(project)), *site_patterns]
