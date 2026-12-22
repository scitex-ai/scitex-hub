"""A name that is a path of the site cannot be registered as a user name.

``/<username>/`` is a profile, so such a user would have no reachable page, and
a later public page could not have its address.
"""

import json

import pytest

from apps.infra.auth_app.forms import SignupForm

# "apps", "explore": live pages. "snapshots", "publications": kept for the
# public pages of project snapshots.
SITE_PATHS = ["snapshots", "Snapshots", "publications", "explore", "healthz", "guest"]


def _form_errors(username):
    form = SignupForm(data={"username": username})
    form.is_valid()
    return [str(e) for e in form.errors.get("username", [])]


@pytest.mark.django_db
@pytest.mark.parametrize("username", SITE_PATHS)
def test_the_sign_up_form_refuses_it(username):
    # Arrange
    refusal = "This username is reserved."
    # Act
    errors = _form_errors(username)
    # Assert
    assert errors == [refusal]


@pytest.mark.django_db
@pytest.mark.parametrize("username", SITE_PATHS)
def test_the_availability_check_says_so(client, username):
    # Arrange
    from django.urls import reverse

    url = reverse("auth_app:api_check_username")
    # Act
    answer = client.post(
        url, json.dumps({"username": username}), content_type="application/json"
    ).json()
    # Assert
    assert answer == {"available": False, "error": "This username is reserved."}


@pytest.mark.django_db
@pytest.mark.parametrize("username", ["snapshots-lab", "explorer", "new-ideas"])
def test_a_name_that_only_starts_like_one_is_free(username):
    # Arrange
    name = username
    # Act
    errors = _form_errors(name)
    # Assert
    assert errors == []
