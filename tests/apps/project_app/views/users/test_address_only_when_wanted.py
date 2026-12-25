"""A person's mail address is seen by others only when the person wants it."""

import pytest
from django.contrib.auth.models import User
from django.test import Client

from apps.infra.accounts_app.models import UserProfile

pytestmark = pytest.mark.django_db

ADDRESS = "ada.private@example.org"


@pytest.fixture
def ada():
    user = User.objects.create_user("ada-lovelace", ADDRESS)
    UserProfile.objects.get_or_create(user=user)
    return user


@pytest.fixture
def somebody():
    client = Client()
    client.force_login(User.objects.create_user("somebody", "s@example.org"))
    return client


@pytest.mark.parametrize("tab", ["", "?tab=overview", "?tab=projects", "?tab=stars"])
def test_a_visitor_does_not_see_the_address(ada, tab):
    # Arrange
    visitor = Client()
    # Act
    page = visitor.get(f"/ada-lovelace/{tab}").content.decode()
    # Assert
    assert ("ada-lovelace" in page, ADDRESS in page) == (True, False)


def test_somebody_signed_in_does_not_see_it_either(ada, somebody):
    # Arrange
    # Act
    page = somebody.get("/ada-lovelace/").content.decode()
    # Assert
    assert ("ada-lovelace" in page, ADDRESS in page) == (True, False)


def test_a_person_can_show_it(ada):
    # Arrange
    UserProfile.objects.filter(user=ada).update(show_email=True)
    # Act
    page = Client().get("/ada-lovelace/").content.decode()
    # Assert
    assert ADDRESS in page


def test_the_search_for_people_gives_names_only(ada, somebody):
    # Arrange
    # Act
    found = somebody.get("/api/users/search/", {"q": "ada"}).json()["users"]
    # Assert
    assert found == [
        {"id": ada.pk, "username": "ada-lovelace", "full_name": "ada-lovelace"}
    ]


def test_the_search_leaves_switched_off_accounts_out(ada, somebody):
    # Arrange
    User.objects.filter(pk=ada.pk).update(is_active=False)
    # Act
    found = somebody.get("/api/users/search/", {"q": "ada"}).json()["users"]
    # Assert
    assert found == []


# EOF
