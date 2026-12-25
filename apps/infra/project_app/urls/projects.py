"""
Projects Feature URLs

Handles project CRUD operations and settings.
Patterns:
- /new/ - Create new project (handled in main config/urls.py)
- /<username>/<slug>/get-started/ - Next steps after creating the project
- /<username>/<slug>/edit/ - Edit project
- /<username>/<slug>/delete/ - Delete project
- /<username>/<slug>/settings/ - Project settings
- /<username>/<slug>/settings/keys/ - Keys found, and the owner's answers
- /<username>/<slug>/settings/collaboration/ - Collaboration settings
- /<username>/<slug>/settings/members/ - Member management
- /<username>/<slug>/settings/guests/ - Invite / revoke guests (POST)
- /<username>/<slug>/settings/members/role/ - Change a member's role (POST)
- /<username>/<slug>/settings/members/remove/ - Remove a member, or leave (POST)
- /<username>/<slug>/settings/integrations/ - Integration settings
- /<username>/<slug>/archive.zip - Download ZIP of the project's files
"""

from django.urls import path

from ..views.collaboration_views import (
    project_collaborate,
    project_members,
)
from ..views.guest_views import project_guests
from ..views.integration_views import (
    github_integration,
)
from ..views.keys import project_keys
from ..views.member_role import member_remove, member_role
from ..views.projects import (
    project_create_from_template,
    project_delete,
    project_edit,
)
from ..views.projects.archive import project_archive_zip
from ..views.projects.copy import project_copy_status, project_copy_view
from ..views.projects.get_started import project_get_started
from ..views.settings_views import (
    project_settings,
)

# No app_name here - namespace is provided by parent (project_app)

# Note: slug and username are passed via kwargs from parent URL pattern
urlpatterns = [
    # Project edit/delete
    path("edit/", project_edit, name="edit"),
    path("delete/", project_delete, name="delete"),
    path(
        "create-from-template/",
        project_create_from_template,
        name="create_from_template",
    ),
    # Next steps for a freshly created project (creation lands here)
    path("get-started/", project_get_started, name="get_started"),
    # Download ZIP (no trailing slash: never a directory browse path)
    path("archive.zip", project_archive_zip, name="archive_zip"),
    # Copy the project (files + history) to an account; owner only
    path("copy/", project_copy_view, name="copy"),
    path("copy/<int:copy_id>/", project_copy_status, name="copy_status"),
    # Settings URLs (GitHub-style /settings/ pattern)
    path("settings/", project_settings, name="settings"),
    path("settings/keys/", project_keys, name="keys"),
    path("settings/collaboration/", project_collaborate, name="collaborate"),
    path("settings/members/", project_members, name="members"),
    path("settings/guests/", project_guests, name="guests"),
    # Another role for somebody who is in the project (POST, JSON)
    path("settings/members/role/", member_role, name="member_role"),
    path("settings/members/remove/", member_remove, name="member_remove"),
    path("settings/integrations/", github_integration, name="github"),
]
