#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Web commits are authored by the signed-in user, not the server.

``api_git_commit`` used to run a bare ``git commit``. On a server with no
global git identity that fails with "Author identity unknown", so every
commit made from the web UI failed; on a server that DOES have one, every
commit would be attributed to the server account instead of the person who
made it.

These tests drive the endpoint over HTTP as a signed-in user against a real
git repository under a temporary ``BASE_DIR``, with git's global/system
config and every identity environment variable removed, then read the
resulting commit back with ``git log``. Nothing about git is mocked.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.accounts_app.models import UserProfile
from apps.infra.project_app.models import Project, ProjectMembership

pytestmark = pytest.mark.django_db

PASSWORD = "TestPass123!"  # pragma: allowlist secret

#: Identity sources git consults besides repo config; all removed per test.
IDENTITY_ENV = (
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
    "EMAIL",
)


@pytest.fixture
def no_git_identity(tmp_path):
    """A process environment in which git knows no one; restored afterwards."""
    home = tmp_path / "home"
    home.mkdir()
    isolated = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    touched = (*isolated, *IDENTITY_ENV)
    saved = {name: os.environ.get(name) for name in touched}
    for name in IDENTITY_ENV:
        os.environ.pop(name, None)
    os.environ.update(isolated)
    yield
    for name, value in saved.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return result.stdout


def _staged_repo(settings, tmp_path, owner: str, slug: str) -> Path:
    """A real repo with one staged file at the project's filesystem path."""
    settings.BASE_DIR = tmp_path / "base"
    repo = settings.BASE_DIR / "data" / "users" / owner / "proj" / slug
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("# lab\n")
    _git(repo, "add", "README.md")
    return repo


def _post_commit(client: Client, owner: str, slug: str, message: str):
    url = reverse(
        "project_app:api_git_commit", kwargs={"username": owner, "slug": slug}
    )
    return client.post(
        url, json.dumps({"message": message}), content_type="application/json"
    )


def _outcome(response, repo: Path) -> tuple:
    """(HTTP status, success, error, [author name/email, committer name/email])."""
    log = subprocess.run(
        ["git", "log", "-1", "--format=%an%n%ae%n%cn%n%ce"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    body = response.json()
    return (
        response.status_code,
        body.get("success"),
        body.get("error"),
        log.stdout.splitlines(),
    )


def test_commit_is_authored_and_committed_by_the_signed_in_user(
    no_git_identity, settings, tmp_path
):
    """No server identity: the commit still lands, as the signed-in user."""
    # Arrange
    owner = User.objects.create_user(
        username="gc-owner",
        password=PASSWORD,
        email="ada@example.org",
        first_name="Ada",
        last_name="Lovelace",
    )
    UserProfile.objects.update_or_create(user=owner, defaults={"show_email": True})
    Project.objects.create(slug="lab", owner=owner, name="lab")
    repo = _staged_repo(settings, tmp_path, "gc-owner", "lab")
    client = Client()
    client.force_login(owner)
    # Act
    response = _post_commit(client, "gc-owner", "lab", "Add README")
    # Assert
    assert _outcome(response, repo) == (
        200,
        True,
        None,
        ["Ada Lovelace", "ada@example.org", "Ada Lovelace", "ada@example.org"],
    )


def test_collaborator_commit_is_attributed_to_the_collaborator_not_the_owner(
    no_git_identity, settings, tmp_path
):
    """Without a name the username; an address not shown stays out of the commit."""
    # Arrange
    owner = User.objects.create_user(
        username="gc-own2", password=PASSWORD, email="owner@example.org"
    )
    writer = User.objects.create_user(
        username="gc-writer", password=PASSWORD, email="kept-private@example.org"
    )
    project = Project.objects.create(slug="lab", owner=owner, name="lab")
    ProjectMembership.objects.create(
        project=project, user=writer, permission_level="write"
    )
    repo = _staged_repo(settings, tmp_path, "gc-own2", "lab")
    client = Client()
    client.force_login(writer)
    # Act
    response = _post_commit(client, "gc-own2", "lab", "Add README")
    # Assert
    assert _outcome(response, repo) == (
        200,
        True,
        None,
        [
            "gc-writer",
            "gc-writer@users.noreply.scitex.ai",
            "gc-writer",
            "gc-writer@users.noreply.scitex.ai",
        ],
    )


# EOF
