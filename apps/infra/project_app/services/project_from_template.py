"""Create a project from a template the way the /new/ page does, without a page.

For callers that have a user but no form: the API's ``hub.projects.create`` and
through it the assistant. One way of creating means one result: the same files,
the same repository, the same rollback when a step fails, and the slow last step
after the answer (``project_setup_background``).
"""

from __future__ import annotations

from django.http import HttpRequest

from ..models import Project

#: What a caller can ask for: the /new/ page's "Recommended" and "Full", or no files.
TEMPLATES = ("minimal", "research", "blank")
DEFAULT_TEMPLATE = "minimal"


class CreationFailed(Exception):
    """Nothing was kept. The text is for the person who asked."""


class _Said:
    """Collects what the creation steps would show on the page."""

    def __init__(self):
        self.errors = []

    def add(self, level, message, extra_tags=""):
        from django.contrib.messages import constants

        if level >= constants.ERROR:
            self.errors.append(str(message))


def create_from_template(
    user,
    *,
    name,
    slug,
    description="",
    visibility="private",
    template=DEFAULT_TEMPLATE,
    with_samples=True,
) -> Project:
    """The finished project, or :class:`CreationFailed` with nothing left behind."""
    from ..views.projects.create import _create_local_project
    from .project_creation import (
        discard_failed_creation,
        find_leftover,
        move_leftover_aside,
        user_project_path,
    )
    from .project_filesystem import get_project_filesystem_manager
    from .project_setup_background import finish_setup

    # A folder no project owns would pass for this project's clone, and a failure
    # would delete it with the rest. It is kept, out of the way.
    leftover = find_leftover(user, slug)
    if leftover is not None:
        try:
            move_leftover_aside(user, leftover)
        except OSError as error:
            raise CreationFailed(
                f'Files of an earlier project "{name}" are in the way and could not '
                "be moved. Choose another name or contact support."
            ) from error
    # The steps report through Django's messages, so they need a request. This one
    # belongs to no page: it carries the user and collects the errors.
    request = HttpRequest()
    request.user = user
    request._messages = said = _Said()
    project, ok = _create_local_project(
        request,
        get_project_filesystem_manager(user),
        {
            "name": name,
            "slug": slug,
            "description": description,
            "visibility": visibility,
            "init_type": "template",
            "template_type": template,
            "git_url": "",
            "with_samples": with_samples,
        },
    )
    folder = user_project_path(user, slug)
    if not ok:
        discard_failed_creation(project, folder)
        raise CreationFailed(" ".join(said.errors) or "The project was not created.")
    finish_setup(project, getattr(project, "_finish_setup", None), project_dir=folder)
    return project


# EOF
