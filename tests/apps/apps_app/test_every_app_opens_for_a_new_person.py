#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Whoever signed in, has no project and opens an app is never stopped.

A new account that opened Writer read "Writer cannot open this project", FigRecipe
answered raw JSON, Clew and Live Paper stayed empty. Now every app that needs
a project leads to the page that makes one and comes back to that app, and every
other app opens. Which apps need one is read from their own manifests, so these
tests run over ALL registered apps and name none in the loop.
"""

from __future__ import annotations

from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model

from apps.infra.project_app.models import Project
from apps.infra.workspace_app.registry import (
    get_all_modules,
    get_module,
    manifest_needs_project,
)
from apps.workspace.apps_app.services.app_audience import unlisted_app_names

pytestmark = pytest.mark.django_db

#: What a browser sends for a click, and what a program sends.
PERSON = {
    "HTTP_ACCEPT": "text/html,application/xhtml+xml,*/*;q=0.8",
    "HTTP_SEC_FETCH_DEST": "document",
}
PROGRAM = {"HTTP_ACCEPT": "*/*"}
#: The ways into an app that the hub serves for each registered app.
ADDRESSES = ("{url}", "/apps/workspace/{name}/")

APPS = [module.name for module in get_all_modules()]
NEEDING = [module.name for module in get_all_modules() if module.needs_project]


def _new_person(client, **flags):
    user = get_user_model().objects.create_user("new-person", password="x", **flags)
    client.force_login(user)
    return user


def _own_project(user, slug="first-study"):
    return Project.objects.create(slug=slug, name=slug, owner=user)


def _to_the_first_project(name):
    return "/new/?" + urlencode({"next": get_module(name).get_url()})


@pytest.mark.parametrize("name", APPS)
def test_no_app_answers_a_new_person_with_an_error_or_raw_data(client, name):
    # Arrange
    user = _new_person(client)
    # Act
    response = client.get(get_module(name).get_url(), follow=True, **PERSON)
    # Assert
    assert name in unlisted_app_names(user) or (
        response.status_code,
        response["Content-Type"].split(";")[0],
    ) == (200, "text/html")


@pytest.mark.parametrize("address", ADDRESSES)
@pytest.mark.parametrize("name", NEEDING)
def test_an_app_that_needs_a_project_leads_to_the_first_one(client, name, address):
    # Arrange
    _new_person(client)
    url = address.format(url=get_module(name).get_url(), name=name)
    # Act
    response = client.get(url, **PERSON)
    # Assert
    assert (response.status_code, response.get("Location")) == (
        302,
        _to_the_first_project(name),
    )


@pytest.mark.parametrize("name", [n for n in APPS if n not in NEEDING])
def test_an_app_that_needs_no_project_does_not_ask_for_one(client, name):
    # Arrange
    _new_person(client)
    # Act
    response = client.get(get_module(name).get_url(), **PERSON)
    # Assert
    assert not response.get("Location", "").startswith("/new/")


@pytest.mark.parametrize("name", NEEDING)
def test_a_person_with_projects_chooses_one_and_the_app_opens(client, name):
    # Arrange
    _own_project(_new_person(client))
    url = get_module(name).get_url()
    # Act
    response = client.get(url, **PERSON)
    # Assert
    assert f'href="{url}?project=new-person%2Ffirst-study"' in response.content.decode()


@pytest.mark.parametrize("name", NEEDING)
def test_a_program_gets_data_instead_of_a_page(client, name):
    # Arrange
    _new_person(client)
    # Act
    response = client.get(get_module(name).get_url(), **PROGRAM)
    # Assert
    assert (response.status_code, response.json()) == (
        404,
        {"error": "Project not available"},
    )


def _with_project(client, name, project, **headers):
    return client.get(get_module(name).get_url(), {"project": project}, **headers)


@pytest.mark.parametrize("name", NEEDING)
def test_a_project_in_the_address_that_does_not_exist_is_a_404_page(client, name):
    # Arrange
    _new_person(client)
    # Act
    response = _with_project(client, name, "nobody/nothing", **PERSON)
    # Assert
    assert (response.status_code, response["Content-Type"].split(";")[0]) == (
        404,
        "text/html",
    )


@pytest.mark.parametrize("sender", [PERSON, PROGRAM])
@pytest.mark.parametrize("name", NEEDING)
def test_a_foreign_project_is_answered_like_one_that_does_not_exist(
    client, name, sender
):
    # Arrange
    _own_project(get_user_model().objects.create_user("somebody"), "secret-study")
    _new_person(client)
    # Act
    answers = [
        (response.status_code, response["Content-Type"])
        for response in (
            _with_project(client, name, "somebody/secret-study", **sender),
            _with_project(client, name, "somebody/no-such-study", **sender),
        )
    ]
    # Assert
    assert answers == [(404, answers[1][1])] * 2


@pytest.mark.parametrize("name", NEEDING)
def test_opening_an_app_makes_no_project(client, name):
    # Arrange
    user = _new_person(client)
    # Act
    client.get(get_module(name).get_url(), follow=True, **PERSON)
    # Assert
    assert not Project.objects.filter(owner=user).exists()


@pytest.mark.parametrize(
    "language, line",
    [
        (
            "ja",
            "Writer にはプロジェクトが必要です。作ると、そのまま Writer が開きます。",
        ),
        ("en", "Writer needs a project. Once you make one, Writer opens."),
    ],
)
def test_the_first_project_page_says_in_one_line_what_happens(client, language, line):
    # Arrange
    _new_person(client)
    client.cookies["django_language"] = language
    # Act
    response = client.get("/apps/writer/", follow=True, **PERSON)
    # Assert
    assert line in response.content.decode()


def test_new_project_without_an_app_promises_none(client):
    # Arrange
    _new_person(client)
    # Act
    response = client.get("/new/", **PERSON)
    # Assert
    assert "data-next-app" not in response.content.decode()


def test_the_rest_of_the_address_is_kept_until_the_app_opens(client):
    # Arrange
    _new_person(client)
    # Act
    response = client.get("/apps/writer/?doc=main", **PERSON)
    # Assert
    assert response["Location"] == "/new/?next=%2Fapps%2Fwriter%2F%3Fdoc%3Dmain"


def test_staff_without_a_project_gets_no_raw_data_from_any_app(client):
    # Arrange
    _new_person(client, is_staff=True)
    urls = [module.get_url() for module in get_all_modules()]
    # Act
    kinds = {url: client.get(url, **PERSON).get("Content-Type", "") for url in urls}
    # Assert
    assert [url for url, kind in kinds.items() if "json" in kind] == []


@pytest.mark.parametrize(
    "manifest, needed",
    [
        ({"scope": "project"}, True),
        ({"scope": "user"}, False),
        ({}, False),
        ({"scope": "project", "scope_capabilities": {"user": True}}, False),
        ({"scope": "project", "scope_capabilities": {"user": False}}, True),
        ({"scope": "project", "mount_policy": {"requires_project": False}}, False),
        ({"scope": "user", "mount_policy": {"requires_project": True}}, True),
    ],
)
def test_the_manifest_says_whether_an_app_needs_a_project(manifest, needed):
    # Arrange
    given = dict(manifest)
    # Act
    answer = manifest_needs_project(given)
    # Assert
    assert answer is needed


# EOF
