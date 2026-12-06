"""Exercise private user feedback through the workspace URL."""

import pytest
from django.urls import reverse

from apps.infra.workspace_app.models import WorkspaceFeedback

pytestmark = pytest.mark.django_db


def test_feedback_redirects_anonymous_submitter_to_sign_in(client):
    # Arrange
    url = reverse("workspace_app:feedback")
    # Act
    response = client.post(url, {"kind": "problem", "message": "The menu is empty."})
    # Assert
    assert response.status_code == 302 and WorkspaceFeedback.objects.count() == 0


def test_feedback_submission_belongs_to_the_signed_in_author(client, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="researcher")
    client.force_login(user)
    url = reverse("workspace_app:feedback")
    # Act
    client.post(url, {"kind": "suggestion", "message": "Add a keyboard shortcut."})
    # Assert
    assert WorkspaceFeedback.objects.values_list(
        "author_id", "kind", "message"
    ).get() == (
        user.pk,
        "suggestion",
        "Add a keyboard shortcut.",
    )


def test_feedback_history_excludes_submissions_from_other_users(
    client, django_user_model
):
    # Arrange
    user = django_user_model.objects.create_user(username="researcher")
    other = django_user_model.objects.create_user(username="colleague")
    WorkspaceFeedback.objects.create(author=user, kind="problem", message="my report")
    WorkspaceFeedback.objects.create(
        author=other, kind="problem", message="another private report"
    )
    client.force_login(user)
    # Act
    response = client.get(reverse("workspace_app:feedback"))
    # Assert
    assert [entry.message for entry in response.context["feedback_page"]] == [
        "my report"
    ]


def test_feedback_rejects_whitespace_only_details(client, django_user_model):
    # Arrange
    user = django_user_model.objects.create_user(username="researcher")
    client.force_login(user)
    url = reverse("workspace_app:feedback")
    # Act
    response = client.post(url, {"kind": "problem", "message": "   "})
    # Assert
    assert response.context["form"].has_error("message", code="required")
