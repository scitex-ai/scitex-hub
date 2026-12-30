"""The sign-up form knows domains that take no mail, and near misses of large ones."""

import json

import pytest
from django.core.cache import cache

from apps.infra.auth_app.forms import SignupForm
from apps.infra.auth_app.mail_domain import problem_with, receives_mail, suggestion_for


@pytest.fixture(autouse=True)
def _checked(settings):
    settings.SIGNUP_MAIL_DOMAIN_CHECK = True
    cache.clear()


@pytest.mark.parametrize(
    "typed, meant",
    [
        ("a@gmial.com", "a@gmail.com"),
        ("a@gamil.com", "a@gmail.com"),
        ("a@gmail.co", "a@gmail.com"),
        ("a@gmail.con", "a@gmail.com"),
        ("a@gmaill.com", "a@gmail.com"),
        ("a@gmail.co.jp", "a@gmail.com"),
        ("a@yaho.co.jp", "a@yahoo.co.jp"),
        ("a@yahoo.co.j", "a@yahoo.co.jp"),
        ("a@yahoo.com.jp", "a@yahoo.co.jp"),
        ("a@outlok.com", "a@outlook.com"),
        ("a.b+c@Hotmial.com", "a.b+c@hotmail.com"),
    ],
)
def test_a_near_miss_gets_the_provider_that_was_meant(typed, meant):
    # Arrange
    expected = meant
    # Act
    found = suggestion_for(typed)
    # Assert
    assert found == expected


@pytest.mark.parametrize(
    "typed",
    [
        "a@gmail.com",
        "a@ymail.com",
        "a@mail.com",
        "a@univ.ac.jp",
        "a@icloud.com",
        "a",
        "",
    ],
)
def test_an_address_that_may_well_be_meant_is_left_alone(typed):
    # Arrange
    expected = ""
    # Act
    found = suggestion_for(typed)
    # Assert
    assert found == expected


@pytest.mark.parametrize(
    "answer, refused", [(False, True), (True, False), (None, False)]
)
def test_only_a_clear_no_of_dns_refuses_the_address(answer, refused):
    # Arrange
    def ask(_domain):
        return answer

    # Act
    problem = problem_with("a@no-mail-here.jp", ask)
    # Assert
    assert bool(problem) is refused


def test_the_refusal_names_what_was_probably_meant():
    # Arrange
    def ask(_domain):
        return False

    # Act
    problem = problem_with("a@gmial.com", ask)
    # Assert
    assert "a@gmail.com" in problem


def test_an_answer_is_remembered():
    # Arrange
    asked = []

    def ask(domain):
        asked.append(domain)
        return True

    # Act
    for _ in range(2):
        receives_mail("univ.ac.jp", ask)
    # Assert
    assert asked == ["univ.ac.jp"]


def test_the_form_refuses_a_reserved_domain():
    # Arrange
    fields = {"email": "a@example.com", "username": "a", "agree_terms": "on"}
    # Act
    form = SignupForm({**fields, "password": "Gx7-quiet-harbour-42"})
    # Assert
    assert form.errors["email"][0].count("example.com") == 1


def test_our_own_release_checks_may_sign_up():
    # Arrange
    address = "check@qa.scitex.invalid"
    # Act
    problem = problem_with(address)
    # Assert
    assert problem == ""


@pytest.mark.django_db
def test_the_hint_while_typing_carries_the_suggestion(client):
    # Arrange
    body = json.dumps({"email": "a@gmial.com"})
    # Act
    answer = client.post(
        "/auth/api/check-email/", body, content_type="application/json"
    )
    # Assert
    assert answer.json()["suggestion"] == "a@gmail.com"
