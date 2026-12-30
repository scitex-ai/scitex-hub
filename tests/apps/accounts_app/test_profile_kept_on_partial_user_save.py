"""A partial save of a User (a login's ``last_login``) leaves its profile alone.

The ``save_user_profile`` signal re-saved ``user.profile`` on every User save.
That copy can be cached from before the profile changed elsewhere, so a login
undid the change (found when a saved "chat only" choice came back off).
"""

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from apps.infra.accounts_app.models import UserProfile


def _stale_user(username: str) -> User:
    """A user whose cached profile predates a change made through the database."""
    user = User.objects.create_user(username)
    UserProfile.objects.get_or_create(user=user)
    user.refresh_from_db()
    user.profile  # cache the profile as it is now
    UserProfile.objects.filter(user=user).update(assistant_chat_only=True)
    return user


@pytest.mark.django_db
def test_a_login_does_not_undo_a_profile_change():
    # Arrange
    user = _stale_user("stale-login")

    # Act: what django.contrib.auth does on every login.
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])

    # Assert
    assert UserProfile.objects.get(user=user).assistant_chat_only is True


@pytest.mark.django_db
def test_a_full_user_save_still_saves_the_profile():
    # Arrange
    user = User.objects.create_user("full-save")
    profile, _ = UserProfile.objects.get_or_create(user=user)
    user.refresh_from_db()
    user.profile.assistant_chat_only = True

    # Act
    user.save()

    # Assert
    assert UserProfile.objects.get(user=user).assistant_chat_only is True
