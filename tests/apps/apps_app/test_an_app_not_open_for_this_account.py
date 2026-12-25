"""A tile everybody sees leads whoever the app refuses to a friendly page.

Pre-installed apps are shown to everyone and only their content depends on the
user (operator, 2026-09-14 15:48Z). An app that is not open for an account
therefore answers inside the site: one sentence and the way back to Home, with
status 403. Two kinds of refusal exist: by the audience an app declares in its
manifest, and by a rule the app keeps itself.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.http import HttpResponse, HttpResponseForbidden
from django.test import RequestFactory, override_settings

from apps.infra.workspace_app.registry import get_module
from apps.workspace.apps_app.services.plugin_guards import PluginMountGuardMiddleware

pytestmark = pytest.mark.django_db

PERSON = {"HTTP_ACCEPT": "text/html", "HTTP_SEC_FETCH_DEST": "document"}
PROGRAM = {"HTTP_ACCEPT": "*/*"}
PAGE = b'data-own-scope-app="restricted"'
REFUSING = [
    pytest.param(
        name,
        marks=pytest.mark.skipif(get_module(name) is None, reason="not installed"),
    )
    for name in ("scitex-cards", "agent-container")
]


@pytest.fixture
def person(client):
    user = get_user_model().objects.create_user("ordinary-person")
    client.force_login(user)
    return user


@pytest.mark.parametrize(
    "language, sentence",
    [
        ("en", "is not open for this account yet."),
        ("ja", "は、このアカウントではまだ使えません。"),
    ],
)
@pytest.mark.parametrize("name", REFUSING)
def test_the_page_says_so_in_one_sentence(client, person, name, language, sentence):
    # Arrange
    client.cookies["django_language"] = language
    # Act
    response = client.get(get_module(name).get_url(), **PERSON)
    # Assert
    assert (response.status_code, sentence in response.content.decode()) == (403, True)


@pytest.mark.parametrize("name", REFUSING)
def test_the_page_is_inside_the_site(client, person, name):
    # Arrange
    url = get_module(name).get_url()
    # Act
    page = client.get(url, **PERSON).content.decode()
    # Assert
    assert ("<html" in page, 'class="btn btn-primary" href="/apps/"' in page) == (
        True,
        True,
    )


@pytest.mark.parametrize("name", REFUSING)
def test_a_program_gets_no_page(client, person, name):
    # Arrange
    url = get_module(name).get_url()
    # Act
    response = client.get(url, **PROGRAM)
    # Assert
    assert (response.status_code, PAGE in response.content) == (403, False)


@pytest.mark.parametrize(
    "path, shown",
    [
        ("/apps/sample/", True),
        ("/apps/sample/?project=a%2Fb", False),
        ("/apps/sample/one-thing/", False),
    ],
)
def test_only_the_refusal_of_the_app_itself_becomes_the_page(person, path, shown):
    # Arrange
    request = RequestFactory().get(path, **PERSON)
    request.user = person
    request.session = {}
    guard = PluginMountGuardMiddleware(lambda _r: HttpResponseForbidden("no"))
    # Act
    with override_settings(PLUGIN_MOUNT_TABLE_OVERRIDE=[("/apps/sample/", "Sample", {})]):
        response = guard(request)
    # Assert
    assert (response.status_code, PAGE in response.content) == (403, shown)


def test_an_app_that_opens_is_left_as_it_is(person):
    # Arrange
    request = RequestFactory().get("/apps/sample/", **PERSON)
    request.user = person
    guard = PluginMountGuardMiddleware(lambda _r: HttpResponse("the app"))
    # Act
    with override_settings(PLUGIN_MOUNT_TABLE_OVERRIDE=[("/apps/sample/", "Sample", {})]):
        response = guard(request)
    # Assert
    assert response.content == b"the app"


# EOF
