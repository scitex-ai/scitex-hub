"""Exercise private user feedback through the workspace URL."""

import json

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


def test_quick_feedback_saves_only_bounded_activity(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="researcher"))
    url = reverse("workspace_app:feedback")
    valid = {"kind": "page", "page": "workspace_app:feedback", "seconds_ago": 12}
    events = [
        {**valid, "unexpected": "never saved"},
        {**valid, "page": "/private/work?key=abc"},
        {**valid, "seconds_ago": 121},
        {**valid, "kind": ["bad type"]},
    ]
    response = client.post(
        url,
        {
            "kind": "problem",
            "message": "An error",
            "include_activity": "1",
            "recent_activity": json.dumps(events),
        },
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 201
    assert response.json() == {"saved": True}
    assert WorkspaceFeedback.objects.get().recent_activity == [valid]


def test_quick_feedback_requires_activity_opt_in(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="researcher"))
    response = client.post(
        reverse("workspace_app:feedback"),
        {
            "kind": "problem",
            "message": "An error",
            "recent_activity": '[{"kind":"page","page":"public_app:landing","seconds_ago":0}]',
        },
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 201
    assert WorkspaceFeedback.objects.get().recent_activity == []


def test_quick_feedback_reports_invalid_form_without_redirect(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="researcher"))
    response = client.post(
        reverse("workspace_app:feedback"),
        {"kind": "problem", "message": " "},
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 400
    assert not WorkspaceFeedback.objects.exists()


@pytest.mark.parametrize("width", [360, 1280])
def test_quick_feedback_keeps_page_and_sends_on_enter(
    client, django_user_model, live_server, settings, width
):
    from playwright.sync_api import expect, sync_playwright

    user = django_user_model.objects.create_user(username="researcher")
    client.force_login(user)
    url = live_server.url + reverse("workspace_app:feedback")
    height = 780
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height})
        page.context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": live_server.url,
                }
            ]
        )
        page.goto(url)
        page.get_by_role("link", name="Send feedback", exact=True).click()
        composer = page.get_by_role("dialog", name="Send feedback")
        field = composer.get_by_label("What happened?")
        expect(field).to_be_focused()
        bounds = composer.bounding_box()
        assert bounds is not None
        # The shared scrollbar gutter can shift the horizontal center a few pixels.
        assert bounds["x"] + bounds["width"] / 2 == pytest.approx(width / 2, abs=8)
        assert bounds["y"] + bounds["height"] / 2 == pytest.approx(height / 2, abs=1)
        field.fill("The page froze")
        field.dispatch_event("keydown", {"key": "Enter", "isComposing": True})
        expect(composer).to_be_visible()
        field.press("Shift+Enter")
        expect(field).to_have_value("The page froze\n")
        composer.get_by_role("checkbox").check()
        field.press("Enter")
        expect(page.get_by_role("status").filter(has_text="Feedback sent.")).to_be_visible()
        assert page.url == url
        browser.close()
    feedback = WorkspaceFeedback.objects.get(author=user)
    assert feedback.message == "The page froze"
    assert any(event["page"] == "workspace_app:feedback" for event in feedback.recent_activity)
