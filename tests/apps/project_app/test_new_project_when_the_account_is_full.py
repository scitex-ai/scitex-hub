"""An account with all its projects: the form says what to do and keeps the entries."""

import pytest
from django.contrib.auth.models import User
from django.utils import translation

from apps.infra.project_app.models import Project

from apps.infra.spend_app.services import gate
from apps.workspace.console_app.models import UserQuota


@pytest.fixture(name="full")
def _full(db, client):
    user = User.objects.create_user("full-owner")
    UserQuota.objects.update_or_create(user=user, defaults={"max_projects": 0})
    client.force_login(user)
    return user


def _send(client, **headers):
    fields = {
        "name": "Basil in shade",
        "description": "Leaves of one summer",
        "init_type": "template",
        "template_type": "research",
        "visibility": "public",
    }
    return client.post("/new/", fields, **headers)


@pytest.mark.parametrize(
    "kept",
    [
        'value="Basil in shade"',
        "Leaves of one summer",
        'serverTab = "full"',
        'href="/apps/my-projects/"',
    ],
)
def test_the_form_keeps_what_was_typed_and_shows_a_way(client, full, kept):
    # Arrange
    expected = 403
    # Act
    answer = _send(client)
    # Assert
    assert (answer.status_code, kept in answer.content.decode()) == (expected, True)


def test_no_project_is_made(client, full):
    # Arrange
    # Act
    _send(client)
    # Assert
    assert not Project.objects.filter(owner=full).exists()


@pytest.mark.parametrize(
    "language, words",
    [
        ("en", "Delete one you no longer need"),
        ("ja", "不要なプロジェクトを削除"),
    ],
)
def test_the_refusal_is_in_the_readers_language(full, language, words):
    # Arrange
    said = ""
    # Act
    with translation.override(language):
        try:
            gate.check_project_quota(full)
        except gate.Refused as refused:
            said = refused.message
    # Assert
    assert words in said


def test_a_program_still_gets_json(client, full):
    # Arrange
    headers = {"HTTP_ACCEPT": "application/json"}
    # Act
    answer = _send(client, **headers)
    # Assert
    assert answer.json()["error"] == "quota_exceeded"
