"""A page made for one account cannot ask a question as another."""

import json
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse


@pytest.fixture
def reader(db):
    user = User.objects.create_user(username="page-account")
    client = Client()
    client.force_login(user)
    return user, client


def _ask(client, **headers):
    return client.post(
        reverse("llm_app:api_chat_stream"),
        data=json.dumps({"prompt": ""}),
        content_type="application/json",
        headers={"Idempotency-Key": str(uuid.uuid4()), **headers},
    )


def test_a_page_of_another_account_is_refused(reader):
    # Arrange
    user, client = reader
    # Act
    answer = _ask(client, **{"X-Page-Account": str(user.pk + 1)})
    # Assert
    assert (answer.status_code, answer.json()["category"]) == (409, "account_changed")


@pytest.mark.parametrize("says", [True, False])
def test_its_own_page_and_one_that_says_nothing_are_not(reader, says):
    # Arrange
    user, client = reader
    headers = {"X-Page-Account": str(user.pk)} if says else {}
    # Act
    answer = _ask(client, **headers)
    # Assert
    assert answer.status_code != 409


def test_the_page_names_its_account(reader):
    # Arrange
    user, client = reader
    # Act
    page = client.get("/chat/?embed=1&ctx_path=/").content.decode()
    # Assert
    assert f'data-account-id="{user.pk}"' in page
