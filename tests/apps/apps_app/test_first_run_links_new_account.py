#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Every Getting-started link works for a brand-new account, and only real work ticks a step.

Operator onboarding review (2026-12-05, new account on prod):
  * all six checklist links must land somewhere sensible for an account with
    no project yet — never an error, raw JSON or a 404;
  * opening Writer alone ticked "Draft your manuscript" (and opening Chat
    ticked "Ask the AI agent"): following a link is not doing the step.
"""

import pytest
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.test import TestCase

from apps.infra.project_app.models import Project
from apps.workspace.apps_app.services.first_run import (
    STEP_KEYS,
    checklist_context,
    mark_step_done,
)

PROJECT_STEPS = ("open_sample_data", "make_figure", "draft_manuscript")
EXPECTED_NEW_ACCOUNT_TARGET = {
    "create_project": "/new/",
    "open_sample_data": "/new/",
    "make_figure": "/new/",
    "draft_manuscript": "/new/",
    "add_references": "/apps/scholar/",
    "ask_agent": "/chat/",
}


def _new_user(username):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password="TestPass123!",  # pragma: allowlist secret
    )


def _done(user):
    return {step["key"]: step["done"] for step in checklist_context(user)["steps"]}


def test_every_step_has_a_new_account_target():
    # Arrange
    declared = set(STEP_KEYS)
    # Act
    covered = set(EXPECTED_NEW_ACCOUNT_TARGET)
    # Assert
    assert covered == declared


@pytest.mark.django_db
@pytest.mark.parametrize("step_key", sorted(EXPECTED_NEW_ACCOUNT_TARGET))
def test_a_new_account_is_sent_to_a_sensible_page(client, step_key):
    # Arrange
    client.force_login(_new_user(f"links-{step_key.replace('_', '-')}"))
    # Act
    response = client.get(f"/apps/getting-started/{step_key}/")
    # Assert
    assert response["Location"] == EXPECTED_NEW_ACCOUNT_TARGET[step_key]


@pytest.mark.django_db
@pytest.mark.parametrize("step_key", PROJECT_STEPS)
def test_a_project_step_tells_a_new_account_to_create_a_project_first(client, step_key):
    # Arrange
    client.force_login(_new_user(f"why-{step_key.replace('_', '-')}"))
    # Act
    response = client.get(f"/apps/getting-started/{step_key}/")
    # Assert
    assert any(
        "Create a project first" in str(m) for m in get_messages(response.wsgi_request)
    )


@pytest.mark.django_db
@pytest.mark.parametrize("step_key", PROJECT_STEPS)
def test_a_project_step_without_a_project_ticks_nothing(client, step_key):
    # Arrange
    user = _new_user(f"noop-{step_key.replace('_', '-')}")
    client.force_login(user)
    # Act
    client.get(f"/apps/getting-started/{step_key}/")
    # Assert
    assert _done(user)[step_key] is False


class FollowingIsNotDoingTest(TestCase):
    def _with_project(self, username):
        user = _new_user(username)
        Project.objects.create(name="Paper", slug="paper", owner=user)
        self.client.force_login(user)
        return user

    def test_opening_writer_does_not_tick_draft_manuscript(self):
        # Arrange
        user = self._with_project("follow-writer")
        # Act
        self.client.get("/apps/getting-started/draft_manuscript/")
        # Assert
        assert _done(user)["draft_manuscript"] is False

    def test_opening_figrecipe_does_not_tick_make_figure(self):
        # Arrange
        user = self._with_project("follow-figure")
        # Act
        self.client.get("/apps/getting-started/make_figure/")
        # Assert
        assert _done(user)["make_figure"] is False

    def test_opening_chat_does_not_tick_ask_agent(self):
        # Arrange
        user = self._with_project("follow-chat")
        # Act
        self.client.get("/apps/getting-started/ask_agent/")
        # Assert
        assert _done(user)["ask_agent"] is False

    def test_opening_scholar_does_not_tick_add_references(self):
        # Arrange
        user = self._with_project("follow-scholar")
        # Act
        self.client.get("/apps/getting-started/add_references/")
        # Assert
        assert _done(user)["add_references"] is False

    def test_opening_the_sample_data_ticks_it(self):
        # Arrange
        user = self._with_project("follow-data")
        # Act
        self.client.get("/apps/getting-started/open_sample_data/")
        # Assert
        assert _done(user)["open_sample_data"] is True

    def test_a_mark_stored_by_an_older_build_does_not_tick_writer(self):
        # Arrange
        user = self._with_project("legacy-mark")
        # Act
        mark_step_done(user, "draft_manuscript")
        # Assert
        assert _done(user)["draft_manuscript"] is False

    def test_the_agent_prompt_is_offered_once_a_project_exists(self):
        # Arrange
        self._with_project("prompt-project")
        # Act
        response = self.client.get("/apps/getting-started/ask_agent/")
        # Assert
        assert response["Location"].startswith("/chat/?prompt=")


# EOF
