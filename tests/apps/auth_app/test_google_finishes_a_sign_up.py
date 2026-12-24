"""An unfinished sign-up and Google with the same address end in one account.

Through allauth's own login flow, with the real adapter; only what Google would
answer is written down here.
"""

import pytest
from allauth.account.models import EmailAddress
from allauth.core import context as allauth_context
from allauth.mfa.models import Authenticator
from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.internal.flows.login import complete_login
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth import get_user_model
from django.contrib.auth.middleware import AuthenticationMiddleware
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import Client, RequestFactory
from django.utils import timezone

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.auth_app.models import EmailVerification, PendingSignup
from apps.infra.project_app.models import Project, ProjectMembership

User = get_user_model()
ADDRESS = "waits.for.a.code@gmail.com"
PASSWORD = "chosen-before-proof-1A!"  # pragma: allowlist secret
PAGE = f"/auth/verify-email/?email={ADDRESS}"


@pytest.fixture(autouse=True)
def _google_is_configured(settings, db):
    settings.SOCIALACCOUNT_PROVIDERS = {
        "google": {
            "APP": {"client_id": "id", "secret": "s", "key": ""}
        }  # pragma: allowlist secret
    }


@pytest.fixture
def unfinished():
    user = User.objects.create_user(
        "waiting", email=ADDRESS, password=PASSWORD, is_active=False
    )
    PendingSignup.objects.create(user=user, email=ADDRESS)
    EmailVerification.objects.create(user=user, email=ADDRESS)
    return user


def _come_with_google(verified=True, email=ADDRESS):
    """Google's answer goes through allauth; the request afterwards."""
    request = RequestFactory().get("/auth/social/google/login/callback/")
    SessionMiddleware(lambda r: None).process_request(request)
    MessageMiddleware(lambda r: None).process_request(request)
    AuthenticationMiddleware(lambda r: None).process_request(request)
    with allauth_context.request_context(request):
        login = SocialLogin(
            user=User(email=email),
            account=SocialAccount(provider="google", uid="sub-1", extra_data={}),
            email_addresses=[
                EmailAddress(email=email, verified=verified, primary=True)
            ],
            provider=get_adapter().get_provider(request, "google"),
        )
        complete_login(request, login)
    return request


def test_they_are_signed_in_under_the_name_they_chose(unfinished):
    # Arrange
    expected = unfinished.username
    # Act
    request = _come_with_google()
    # Assert
    assert (request.user.is_authenticated, request.user.username) == (True, expected)


def test_there_is_one_working_account(unfinished):
    # Arrange
    expected = [("waiting", ADDRESS, True)]
    # Act
    _come_with_google()
    # Assert
    assert list(User.objects.values_list("username", "email", "is_active")) == expected


def _left_a_session(user):
    client = Client()
    client.force_login(user)
    User.objects.filter(pk=user.pk).update(last_login=None)
    return client


def _left_an_api_key(user):
    APIKey.create_key(user, "left behind", scopes=["*"])


def _left_a_second_factor(user):
    Authenticator.objects.create(user=user, type=Authenticator.Type.TOTP, data={})


def _left_another_address(user):
    EmailAddress.objects.create(user=user, email="other@univ.ac.jp", verified=False)


def _left_a_membership(user):
    owner = User.objects.create_user("inviter", email="inviter@univ.ac.jp")
    project = Project.objects.create(name="p", slug="p", owner=owner)
    ProjectMembership.objects.create(project=project, user=user)


def test_the_password_of_the_unfinished_sign_up_opens_nothing(unfinished):
    # Arrange
    _come_with_google()
    # Act
    opened = Client().login(username="waiting", password=PASSWORD)
    # Assert
    assert opened is False


def test_a_session_of_the_unfinished_sign_up_opens_nothing(unfinished):
    # Arrange
    left = _left_a_session(unfinished)
    _come_with_google()
    # Act
    page = left.get("/accounts/settings/profile/")
    # Assert
    assert page.status_code == 302


@pytest.mark.parametrize(
    "leave, kind",
    [
        (_left_an_api_key, APIKey),
        (_left_a_second_factor, Authenticator),
        (_left_a_membership, ProjectMembership),
    ],
    ids=["API key", "second factor", "membership"],
)
def test_what_the_unproven_person_left_is_gone(unfinished, leave, kind):
    # Arrange
    leave(unfinished)
    # Act
    _come_with_google()
    # Assert
    assert not kind.objects.exists()


def test_another_address_the_unproven_person_left_is_gone(unfinished):
    # Arrange
    _left_another_address(unfinished)
    # Act
    _come_with_google()
    # Assert
    assert list(EmailAddress.objects.values_list("email", flat=True)) == [ADDRESS]


def _was_signed_in(user):
    User.objects.filter(pk=user.pk).update(last_login=timezone.now())


def _was_verified(user):
    EmailVerification.objects.filter(user=user).update(is_verified=True)


def _has_work(user):
    Project.objects.create(name="work", slug="work", owner=user)


def _has_another_provider(user):
    SocialAccount.objects.create(user=user, provider="orcid", uid="0000-0001")


@pytest.mark.parametrize(
    "before", [_was_signed_in, _was_verified, _has_work, _has_another_provider]
)
def test_an_account_that_was_ever_used_does_not_make_way(unfinished, before):
    # Arrange
    before(unfinished)
    # Act
    request = _come_with_google()
    # Assert
    assert (request.user.is_authenticated, User.objects.get().pk) == (
        False,
        unfinished.pk,
    )


def test_nothing_waits_for_a_code_any_more(unfinished):
    # Arrange
    _come_with_google()
    # Act
    waiting = PendingSignup.objects.all()
    # Assert
    assert not waiting.exists()


def test_the_next_time_google_opens_the_same_account(unfinished):
    # Arrange
    _come_with_google()
    # Act
    request = _come_with_google()
    # Assert
    assert request.user.username == "waiting"


def test_an_address_google_has_not_verified_opens_nothing(unfinished):
    # Arrange
    _come_with_google(verified=False)
    # Act
    unfinished.refresh_from_db()
    # Assert
    assert (unfinished.is_active, unfinished.check_password(PASSWORD)) == (False, True)


def test_an_address_google_has_not_verified_signs_nobody_in(unfinished):
    # Arrange
    verified = False
    # Act
    request = _come_with_google(verified=verified)
    # Assert
    assert request.user.is_authenticated is False


def test_an_account_that_was_switched_off_stays_off(unfinished):
    # Arrange
    PendingSignup.objects.all().delete()
    # Act
    request = _come_with_google()
    # Assert
    assert request.user.is_authenticated is False


@pytest.mark.parametrize("address", [PAGE, "/auth/signup/"])
def test_the_line_about_google_is_there_where_google_is_configured(client, address):
    # Arrange
    marker = "data-google-instead"
    # Act
    html = client.get(address).content.decode()
    # Assert
    assert marker in html


@pytest.mark.parametrize("address", [PAGE, "/auth/signup/"])
def test_the_line_is_not_there_without_google(client, settings, address):
    # Arrange
    settings.SOCIALACCOUNT_PROVIDERS = {}
    # Act
    html = client.get(address).content.decode()
    # Assert
    assert "With Google you need no code" not in html
