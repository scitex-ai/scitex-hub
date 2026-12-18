#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A project name is a repository name (owner/name), never free text.

Seen on dev (2026-12-12): the Live Paper project selector showed "Record
Forward, Verify Backward (latest)", a paper title stored in ``Project.name``
by a path that did not validate. The rule is now enforced in ``Project.save``
for every create and rename, a readable label lives in ``Project.title``, and
``fix_project_names`` repairs rows made before the rule.
"""

from __future__ import annotations

from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.project_scope import HubProjectProvider
from scitex_hub.project import validate_project_name

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
PAPER_TITLE = "Record Forward, Verify Backward (latest)"


def test_the_model_helper_uses_the_client_package_rule():
    # Arrange
    name = "a b"
    # Act
    result = Project.validate_repository_name(name)
    # Assert
    assert result == validate_project_name(name)


@pytest.fixture
def owner(db):
    return User.objects.create_user("naming-owner", password=PASSWORD)


def _legacy_project(owner, name, slug):
    """A row whose name was written before the rule (bypassing save)."""
    project = Project.objects.create(
        name=f"{slug}-before", slug=slug, description="", owner=owner
    )
    Project.objects.filter(pk=project.pk).update(name=name)
    return Project.objects.get(pk=project.pk)


@pytest.mark.django_db
def test_create_with_free_text_name_is_refused(owner):
    # Arrange
    fields = dict(name="My Paper, final", slug="my-paper", description="")
    # Act
    # Assert
    with pytest.raises(ValidationError):
        Project.objects.create(owner=owner, **fields)


@pytest.mark.django_db
def test_rename_to_free_text_is_refused(owner):
    # Arrange
    project = Project.objects.create(
        name="my-paper", slug="my-paper", description="", owner=owner
    )
    project = Project.objects.get(pk=project.pk)
    # Act
    project.name = "My Paper"
    # Assert
    with pytest.raises(ValidationError):
        project.save()


@pytest.mark.django_db
def test_title_holds_the_readable_label(owner):
    # Arrange
    project = Project.objects.create(
        name="my-paper",
        title="My Paper, final",
        slug="my-paper",
        description="",
        owner=owner,
    )
    # Act
    stored = Project.objects.get(pk=project.pk)
    # Assert
    assert stored.title == "My Paper, final"


@pytest.mark.django_db
def test_a_row_made_before_the_rule_still_saves_other_edits(owner):
    # Arrange
    project = _legacy_project(owner, "Legacy Title, old", "legacy")
    # Act
    project.description = "edited"
    project.save()
    # Assert
    assert Project.objects.get(pk=project.pk).description == "edited"


@pytest.mark.django_db
def test_fix_project_names_dry_run_writes_nothing(owner):
    # Arrange
    project = _legacy_project(owner, PAPER_TITLE, "clew-paper")
    # Act
    call_command("fix_project_names", "--owner", owner.username, stdout=StringIO())
    # Assert
    assert Project.objects.get(pk=project.pk).name == PAPER_TITLE


@pytest.mark.django_db
def test_fix_project_names_dry_run_proposes_the_slug(owner):
    # Arrange
    _legacy_project(owner, PAPER_TITLE, "clew-paper")
    out = StringIO()
    # Act
    call_command("fix_project_names", "--owner", owner.username, stdout=out)
    # Assert
    assert "-> 'clew-paper'" in out.getvalue()


@pytest.mark.django_db
def test_fix_project_names_apply_moves_the_text_into_title(owner):
    # Arrange
    project = _legacy_project(owner, PAPER_TITLE, "clew-paper")
    # Act
    call_command(
        "fix_project_names", "--owner", owner.username, "--apply", stdout=StringIO()
    )
    # Assert
    fixed = Project.objects.get(pk=project.pk)
    assert (fixed.name, fixed.title) == ("clew-paper", PAPER_TITLE)


@pytest.mark.django_db
def test_fix_project_names_count_is_zero_after_apply(owner):
    # Arrange
    _legacy_project(owner, PAPER_TITLE, "clew-paper")
    call_command(
        "fix_project_names", "--owner", owner.username, "--apply", stdout=StringIO()
    )
    out = StringIO()
    # Act
    call_command("fix_project_names", "--owner", owner.username, "--count", stdout=out)
    # Assert
    assert out.getvalue().strip() == "0 of 1 projects"


@pytest.mark.django_db
def test_fix_does_not_take_a_name_another_project_uses(owner):
    # Arrange
    Project.objects.create(name="paper", slug="paper-old", description="", owner=owner)
    project = _legacy_project(owner, "The Paper", "paper")
    # Act
    call_command(
        "fix_project_names", "--owner", owner.username, "--apply", stdout=StringIO()
    )
    # Assert
    assert Project.objects.get(pk=project.pk).name == "the-paper"


@pytest.mark.django_db
def test_selector_shows_owner_slash_name_and_the_title_as_detail(owner):
    # Arrange
    Project.objects.create(
        name="clew-paper",
        title="Record Forward, Verify Backward",
        slug="clew-paper",
        description="",
        owner=owner,
    )
    request = RequestFactory().get("/")
    request.user = owner
    # Act
    entries = HubProjectProvider().list_projects(request)
    # Assert
    entry = next(e for e in entries if e.id == "naming-owner/clew-paper")
    assert (entry.name, entry.detail) == (
        "naming-owner/clew-paper",
        "Record Forward, Verify Backward",
    )
