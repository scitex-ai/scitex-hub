"""The settings section, and the hint on the keeper's approval page."""

from __future__ import annotations

import pytest
from django.urls import reverse

from apps.infra.public_app.templatetags.vite import _is_dev_app_entry
from tests.mfa_session import force_login_with_mfa

pytestmark = pytest.mark.django_db
HINT = "data-push-hint"


@pytest.fixture
def settings_page(client, person):
    def page(language="en"):
        client.force_login(person)
        client.cookies["django_language"] = language
        return client.get(reverse("accounts_app:profile_edit")).content.decode()

    return page


@pytest.fixture
def review_page(client, administrator):
    def page():
        force_login_with_mfa(client, administrator)
        return client.get("/security/keeper/review/").content.decode()

    return page


def test_without_a_key_the_section_says_so(settings_page, settings):
    # Arrange
    settings.PUSH_VAPID_PRIVATE_KEY = ""
    # Act
    page = settings_page()
    # Assert
    assert (
        "Notifications are not set up on this site." in page,
        "data-push-allow" in page,
    ) == (True, False)


def test_the_section_gives_the_browser_the_public_key_only(settings_page, push_site):
    # Arrange
    secret = push_site.PUSH_VAPID_PRIVATE_KEY.splitlines()[1]
    # Act
    page = settings_page()
    # Assert
    assert (
        f'data-push-key="{push_site.PUSH_VAPID_PUBLIC_KEY}"' in page,
        secret in page,
    ) == (True, False)


def test_the_section_lists_the_devices(settings_page, person, add_device):
    # Arrange
    device = add_device(person)
    # Act
    page = settings_page()
    # Assert
    assert f'data-push-device="{device.public_id}"' in page


def test_the_section_is_in_japanese(settings_page, push_site, japanese):
    # Arrange
    # Act
    page = settings_page("ja")
    # Assert
    assert "この端末への通知" in page


@pytest.mark.parametrize("entry", ["push_app/settings", "push_app/hint"])
def test_production_serves_the_built_script(entry):
    # Arrange
    # Act
    development_only = _is_dev_app_entry(entry)
    # Assert
    assert development_only is False


def test_the_approval_page_offers_notifications(review_page, keeper):
    # Arrange
    # Act
    page = review_page()
    # Assert
    assert (HINT in page, "#notifications" in page) == (True, True)


def test_the_approval_page_promises_nothing_while_the_keeper_is_not_asked(
    review_page, keeper, push_site
):
    # Arrange
    push_site.KEEPER_NOTIFY_ENABLED = False
    # Act
    page = review_page()
    # Assert
    assert (HINT in page, "Keeper approvals" in page) == (False, True)
