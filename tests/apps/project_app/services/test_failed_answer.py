"""The sentences of failed_answer, in the language of the request."""

import json

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils import translation

from apps.infra.project_app.services.failed_answer import told

GENERAL = "This did not work. Please try again, and tell us if it happens again."


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (OSError(13, "Permission denied", "/srv/data/users/x"), GENERAL),
        (ValidationError("Choose a shorter name."), "Choose a shorter name."),
    ],
)
def test_only_words_written_for_people_are_shown(exc, expected):
    # Arrange
    # Act
    with translation.override("en"):
        words = told(exc)
    # Assert
    assert words == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "This project was not found."),
        ("ja", "プロジェクトが見つかりません。"),
    ],
)
def test_a_shared_sentence_follows_the_language_of_the_request(language, expected):
    # Arrange
    client = Client()
    client.force_login(User.objects.create_user("words", "w@example.org"))
    client.cookies["django_language"] = language
    # Act
    answer = client.post(
        "/apps/my-projects/api/set-active-project/",
        json.dumps({"project_id": 999999}),
        content_type="application/json",
    )
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (404, expected)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("en", "This username is reserved."),
        ("ja", "このユーザー名は使えません。"),
    ],
)
def test_the_sign_up_page_speaks_the_visitors_language(language, expected):
    # Arrange
    client = Client()
    client.cookies["django_language"] = language
    # Act
    answer = client.post(
        "/auth/api/check-username/",
        json.dumps({"username": "admin"}),
        content_type="application/json",
    )
    # Assert
    assert answer.json()["error"] == expected


@pytest.mark.django_db
def test_a_visitor_with_a_damaged_file_does_not_read_a_path_of_the_server():
    # Arrange
    damaged = SimpleUploadedFile("figure.png", b"this is no picture")
    # Act
    answer = Client().post("/api/read-image-metadata/", {"image": damaged})
    # Assert
    assert (answer.status_code, answer.json()["error"]) == (500, GENERAL)
