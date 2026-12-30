"""A person's mail address is in no answer to anybody else, unless the person shows it.

The walk goes over all addresses the site has, as in
test_a_project_one_cannot_open_is_not_there.py: a new page that names people is
walked from its first day. Page, source, script data and headers are looked at.
"""

from __future__ import annotations

import re
import subprocess

import pytest
from django.db import transaction
from django.test import Client
from django.urls import get_resolver

from apps.infra.accounts_app.models import APIKey, UserProfile
from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.models.issues.issue import Issue, IssueComment
from apps.infra.project_app.services.project_creation import user_project_path
from apps.infra.project_app.views.repository.api.git_utils import git_identity_env
from tests.security.test_a_project_one_cannot_open_is_not_there import (
    _ARGUMENT,
    NUMBER,
    OWNER,
    SLUG,
    _patterns,
)

pytestmark = [pytest.mark.django_db, pytest.mark.security]

KEEPER, HELPER = "tide-keeper", "tide-helper"
#: No other text holds these words, so half an address is found, too.
HIDDEN = re.compile(r"zq7keeper|zq7helper|zq7mail", re.IGNORECASE)


def _person(django_user_model, name, local):
    user = django_user_model.objects.create_user(name, f"{local}@zq7mail.example.org")
    UserProfile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def world(django_user_model, settings, tmp_path):
    """A public project with two people, a commit, an issue and a comment."""
    settings.BASE_DIR = tmp_path
    keeper = _person(django_user_model, KEEPER, "zq7keeper")
    helper = _person(django_user_model, HELPER, "zq7helper")
    project = Project(name="tides", slug="tides", owner=keeper, visibility="public")
    Project.objects.bulk_create([project])
    ProjectMembership.objects.create(
        project=project, user=helper, permission_level="write"
    )
    folder = user_project_path(keeper, "tides")
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("Tides\n")
    for words in (
        ["init", "-q", "-b", "main"],
        ["add", "-A"],
        ["commit", "-q", "--no-gpg-sign", "-m", "first"],
    ):
        subprocess.run(
            ["git", *words],
            cwd=folder,
            check=True,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin", **git_identity_env(helper)},
        )
    issue = Issue.objects.create(project=project, author=keeper, number=1, title="one")
    IssueComment.objects.create(issue=issue, author=helper, content="two")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=folder, capture_output=True, text=True
    ).stdout.strip()
    stranger = django_user_model.objects.create_user("passer-by", "p@example.org")
    return {"project": project, "commit": commit, "keeper": keeper, "other": stranger}


def _address(route, world):
    """The address of ``route`` for these people, their project and its first things."""

    def value(match):
        kind, name = match.group(1), match.group(2)
        if name in OWNER:
            return KEEPER
        if name in SLUG:
            return "tides"
        if name in NUMBER:
            return str(world["project"].pk)
        if name == "user_id":
            return str(world["keeper"].pk)
        if "commit" in name or "hash" in name or "sha" in name:
            return world["commit"]
        if kind == "int":
            return "1"
        if kind == "uuid":
            return str(world["keeper"].profile.public_id)
        return "README.md" if kind == "path" else "main"

    return "/" + re.sub(r"<(?:(\w+):)?(\w+)>", value, route).lstrip("/")


def _client(world, viewer):
    client = Client(raise_request_exception=False)
    if viewer == "somebody else":
        client.force_login(world["other"])
    if viewer == "the owner":  # knows the names of the members, not their addresses
        client.force_login(world["keeper"])
    if viewer == "a program with a key":
        _row, raw = APIKey.create_key(world["other"], "walk", scopes=["*"])
        client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {raw}"
    return client


@pytest.mark.parametrize(
    "viewer", ["signed out", "somebody else", "a program with a key", "the owner"]
)
def test_no_answer_holds_an_address(world, viewer):
    # Arrange
    client = _client(world, viewer)
    told, seen = [], 0
    hidden = HIDDEN if viewer != "the owner" else re.compile("zq7helper", re.IGNORECASE)
    # Act
    for route in sorted(set(_patterns(get_resolver()))):
        address = _address(route, world)
        if _ARGUMENT.search(address):
            continue
        for asked in ({}, {"q": "tide", "username": KEEPER, "project": f"{KEEPER}/tides"}):
            with transaction.atomic():
                answer = client.get(address, asked)
                transaction.set_rollback(True)
            body = "" if answer.streaming else answer.content.decode("utf-8", "replace")
            seen += KEEPER in body
            found = hidden.search(body + str(answer.headers))
            if found:
                told.append(f"{address} {asked and 'asked'} {found[0]}")
    # Assert
    assert (told, seen > 5) == ([], True), "\n".join(told)


def test_who_wants_it_is_in_the_commits_with_the_address(django_user_model):
    # Arrange
    user = _person(django_user_model, KEEPER, "zq7keeper")
    UserProfile.objects.filter(user=user).update(show_email=True)
    user = django_user_model.objects.get(pk=user.pk)
    # Act
    identity = git_identity_env(user)["GIT_AUTHOR_EMAIL"]
    # Assert
    assert identity == "zq7keeper@zq7mail.example.org"


# EOF
