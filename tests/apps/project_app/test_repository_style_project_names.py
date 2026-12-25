"""Project name checks agree from forms and APIs down to the name validator."""

import json

import pytest
from django.contrib.auth.models import User
from django.test import RequestFactory

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.api.name_availability import (
    api_check_name_availability,
)
from apps.infra.project_app.views.api.project_crud import api_project_create


@pytest.mark.parametrize(
    "name", ["a b", "a,b", "a\tb", "a\n", " a", "a ", "実験", "a" * 101]
)
def test_repository_name_rejects_disallowed_characters_and_length(name):
    # Arrange / Act
    valid, _ = Project.validate_repository_name(name)
    # Assert
    assert not valid


@pytest.mark.parametrize("name", ["A", "my-project_1.0", "a" * 100])
def test_repository_name_accepts_github_style_names(name):
    # Arrange / Act
    valid, _ = Project.validate_repository_name(name)
    # Assert
    assert valid


def test_project_create_and_availability_reject_the_same_name():
    # Arrange
    factory = RequestFactory()
    name = "Record Forward, Verify Backward"
    check = factory.get("/name", {"name": name})
    create = factory.post("/create", {"name": name}, content_type="application/json")
    check.user = create.user = User(username="fixture")

    # Act
    availability = json.loads(api_check_name_availability(check).content)
    response = api_project_create(create)

    # Assert
    assert (availability["available"], response.status_code) == (False, 400)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("実験", "半角英数字"),
        ("api", "予約語"),
        ("trial.git", "末尾"),
        ("", "入力してください"),
    ],
)
def test_name_check_explains_invalid_names_in_japanese(
    name, expected, compiled_catalogs
):
    from django.utils import translation

    request = RequestFactory().get("/name", {"name": name})
    request.user = User(username="fixture")
    with translation.override("ja"):
        data = json.loads(api_check_name_availability(request).content)
    assert data["available"] is False
    assert expected in data["message"]


@pytest.mark.django_db
def test_incomplete_check_reports_both_outage_and_leftover(
    monkeypatch, compiled_catalogs
):
    from unittest.mock import Mock

    from django.utils import translation

    request = RequestFactory().get("/name", {"name": "trial"})
    (request.user,) = User.objects.bulk_create([User(username="name-check")])
    monkeypatch.setattr(
        "apps.infra.gitea_app.api_client.GiteaClient", Mock(side_effect=TimeoutError())
    )
    monkeypatch.setattr(
        "apps.infra.project_app.services.project_creation.find_leftover",
        lambda *_args: "previous",
    )
    with translation.override("ja"):
        data = json.loads(api_check_name_availability(request).content)
    assert data["available"] and data["unchecked"] and data["leftover"]
    assert "確認できません" in data["message"]
    assert "移します" in data["message"]
    assert "使用できます" not in data["message"]


@pytest.mark.django_db
@pytest.mark.parametrize("status", [404, 503])
def test_only_missing_repository_confirms_availability(monkeypatch, status):
    from unittest.mock import Mock

    from apps.infra.gitea_app.exceptions import GiteaAPIError

    request = RequestFactory().get("/name", {"name": "study404"})
    (request.user,) = User.objects.bulk_create([User(username="name-check")])
    client = Mock()
    client.return_value.get_repository.side_effect = GiteaAPIError(
        "lookup failed for study404", status_code=status
    )
    monkeypatch.setattr("apps.infra.gitea_app.api_client.GiteaClient", client)
    monkeypatch.setattr(
        "apps.infra.project_app.services.project_creation.find_leftover",
        lambda *_args: None,
    )
    data = json.loads(api_check_name_availability(request).content)
    assert data["available"] is True
    assert data.get("unchecked", False) == (status != 404)
