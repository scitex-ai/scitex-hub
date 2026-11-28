"""A project kept after a partial creation failure still gets its Writer.

The create view used to return as soon as a handler reported failure, before
readying the Writer workspace. The research-template handler reports failure
when its Gitea publication fails but keeps the project locally, so that kept
project opened without its Writer engine. The view now readies the Writer for
every project whose row survived its handler; ``project_was_kept`` is that
decision. Real database rows, no doubles.
"""

import pytest
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.projects.create_handlers import project_was_kept


@pytest.mark.django_db
def test_a_project_kept_after_a_partial_failure_counts_as_kept():
    # Arrange
    owner = User.objects.create_user(username="kept-owner")
    project = Project.objects.create(owner=owner, slug="kept-study", name="Kept")
    # Act
    kept = project_was_kept(project)
    # Assert
    assert kept is True


@pytest.mark.django_db
def test_a_project_its_handler_deleted_does_not_count_as_kept():
    # Arrange
    owner = User.objects.create_user(username="deleted-owner")
    project = Project.objects.create(owner=owner, slug="gone-study", name="Gone")
    Project.objects.filter(pk=project.pk).delete()
    # Act
    kept = project_was_kept(project)
    # Assert
    assert kept is False
