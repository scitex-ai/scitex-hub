"""Passkeys: register, sign in, second factor, re-authentication, and refusals.

The whole ceremony runs through the real URLs, sessions and verifiers; the
device is ``tests/soft_passkey.py`` (real ES256 keys and signatures). Rules
under test: apps/infra/auth_app/passkeys and apps/infra/auth_app/mfa_policy.py.
"""

from __future__ import annotations

import json
import re
import time

import pytest
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import (
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
)
from django.conf import settings as django_settings
from django.contrib.auth import SESSION_KEY
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, RequestFactory
from django.urls import reverse

from apps.infra.auth_app.account_switching.second_factor import verify_second_factor
from apps.infra.auth_app.models import LoginHistory
from apps.infra.auth_app.passkeys.site import passkey_origin, passkeys_available
from tests.soft_passkey import SoftPasskey

pytestmark = pytest.mark.django_db

HOST = "hub.example"
ORIGIN = f"https://{HOST}"
PASSWORD = "Passkey-Probe-Passw0rd!"  # pragma: allowlist secret
ADMIN_INDEX = "/" + django_settings.ADMIN_URL_PATH


@pytest.fixture(autouse=True)
def _site(settings):
    settings.SITE_URL = ORIGIN
    settings.ALLOWED_HOSTS = ["*"]
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def make_user(django_user_model):
    def make(username, **flags):
        return django_user_model.objects.create_user(
            username, f"{username}@example.com", PASSWORD, **flags
        )

    return make


def browser(user=None) -> Client:
    client = Client(HTTP_HOST=HOST)
    if user is not None:
        client.force_login(user)
    return client


def confirm_password(client) -> None:
    client.post(reverse("account_reauthenticate"), {"password": PASSWORD})


def page_options(response) -> dict:
    """The ceremony options as the page hands them to passkeys.ts."""
    found = re.search(
        r'<script id="passkey-options" type="application/json">(.*?)</script>',
        response.content.decode(),
        re.S,
    )
    return json.loads(found.group(1))


def post_credential(client, url_name, credential, **extra):
    return client.post(
        reverse(url_name), {"credential": json.dumps(credential), **extra}
    )


def add_passkey(client, name="My iPhone", **device_options) -> SoftPasskey:
    """Create a passkey in a session that has confirmed itself recently."""
    device = SoftPasskey(ORIGIN)
    options = page_options(client.get(reverse("mfa_add_webauthn")))
    post_credential(
        client,
        "mfa_add_webauthn",
        device.create(options, **device_options),
        name=name,
    )
    return device


def user_with_passkey(user) -> SoftPasskey:
    client = browser(user)
    confirm_password(client)
    return add_passkey(client)


def sign_in_options(client) -> dict:
    response = client.get(reverse("mfa_login_webauthn"), HTTP_ACCEPT="application/json")
    return response.json()["request_options"]


def sign_in(client, device, *, extra=None, **device_options):
    answer = device.get(sign_in_options(client), **device_options)
    return post_credential(client, "mfa_login_webauthn", answer, **(extra or {}))


def signed_in_as(client):
    return client.session.get(SESSION_KEY)


def passkeys_of(user):
    return Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN)


def totp_code(secret: str) -> str:
    return format_hotp_value(
        hotp_value(secret, int(time.time()) // mfa_settings.TOTP_PERIOD)
    )


def staff_with_app_and_passkey(make_user, username) -> tuple:
    """A staff account as the pages make it: app first, passkey after a code."""
    user = make_user(username, is_staff=True, is_superuser=True)
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    RecoveryCodes.activate(user)
    client = browser(user)
    client.post(reverse("mfa_reauthenticate"), {"code": totp_code(secret)})
    return user, add_passkey(client)


# ── adding, naming, listing, removing ───────────────────────────────────


def test_a_member_adds_a_named_passkey(make_user):
    # Arrange
    user = make_user("pk-add")
    client = browser(user)
    confirm_password(client)
    # Act
    add_passkey(client, name="Work laptop")
    # Assert
    assert [str(row) for row in passkeys_of(user)] == ["Work laptop"]


def test_adding_a_passkey_asks_for_a_recent_sign_in(make_user):
    # Arrange
    client = browser(make_user("pk-recent"))
    # Act
    response = client.get(reverse("mfa_add_webauthn"))
    # Assert
    assert response["Location"].split("?")[0] == reverse("account_reauthenticate")


def test_adding_a_passkey_posts_nothing_without_a_recent_sign_in(make_user):
    # Arrange
    user = make_user("pk-recent-post")
    client = browser(user)
    # Act
    post_credential(client, "mfa_add_webauthn", {"id": "x"}, name="x")
    # Assert
    assert not passkeys_of(user).exists()


def test_a_second_factor_account_shows_it_before_adding_a_passkey(make_user):
    # Arrange: a session that never passed the second factor
    user = make_user("pk-second-first")
    TOTP.activate(user, generate_totp_secret())
    client = browser(user)
    confirm_password(client)
    # Act
    response = client.get(reverse("mfa_add_webauthn"))
    # Assert
    assert response["Location"].split("?")[0] == reverse("mfa_reauthenticate")


def test_the_browser_is_asked_for_a_verified_passkey_that_signs_in_alone(make_user):
    # Arrange
    client = browser(make_user("pk-options"))
    confirm_password(client)
    # Act
    public_key = page_options(client.get(reverse("mfa_add_webauthn")))["publicKey"]
    # Assert
    assert {
        "residentKey": "required",
        "userVerification": "required",
    }.items() <= public_key["authenticatorSelection"].items()


def test_a_passkey_made_without_user_verification_is_not_added(make_user):
    # Arrange
    user = make_user("pk-add-unverified")
    client = browser(user)
    confirm_password(client)
    # Act
    add_passkey(client, verified=False)
    # Assert
    assert not passkeys_of(user).exists()


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "https://dev.hub.example", "http://hub.example"],
)
def test_a_passkey_made_on_another_origin_is_not_added(make_user, origin):
    # Arrange
    user = make_user("pk-add-origin")
    client = browser(user)
    confirm_password(client)
    # Act
    add_passkey(client, origin=origin)
    # Assert
    assert not passkeys_of(user).exists()


def test_the_settings_list_the_passkey(make_user):
    # Arrange
    user = make_user("pk-list")
    user_with_passkey(user)
    # Act
    html = browser(user).get(reverse("accounts_app:profile_edit")).content.decode()
    # Assert
    assert "<strong>My iPhone</strong>" in html


def test_a_passkey_can_be_renamed(make_user):
    # Arrange
    user = make_user("pk-rename")
    client = browser(user)
    confirm_password(client)
    add_passkey(client)
    url = reverse("mfa_edit_webauthn", kwargs={"pk": passkeys_of(user).get().pk})
    # Act
    client.post(url, {"name": "Old phone"})
    # Assert
    assert str(passkeys_of(user).get()) == "Old phone"


def test_removing_a_passkey_asks_for_a_recent_sign_in(make_user):
    # Arrange
    user = make_user("pk-remove-recent")
    user_with_passkey(user)
    url = reverse("mfa_remove_webauthn", kwargs={"pk": passkeys_of(user).get().pk})
    # Act
    browser(user).post(url)
    # Assert
    assert passkeys_of(user).count() == 1


def test_another_users_passkey_cannot_be_removed(make_user):
    # Arrange
    owner = make_user("pk-remove-owner")
    user_with_passkey(owner)
    client = browser(make_user("pk-remove-other"))
    confirm_password(client)
    url = reverse("mfa_remove_webauthn", kwargs={"pk": passkeys_of(owner).get().pk})
    # Act
    response = client.post(url)
    # Assert
    assert response.status_code == 404


def test_the_pages_let_the_browser_send_its_origin_with_the_form(make_user):
    # Arrange: with "no-referrer" a browser posts "Origin: null", which the
    # CSRF check refuses
    client = browser(make_user("pk-referrer"))
    # Act
    html = client.get(reverse("account_reauthenticate")).content.decode()
    # Assert
    assert '<meta name="referrer" content="same-origin">' in html


# ── signing in ──────────────────────────────────────────────────────────


def test_a_passkey_signs_in_without_user_name_and_password(make_user):
    # Arrange
    user = make_user("pk-in")
    device = user_with_passkey(user)
    client = browser()
    # Act
    sign_in(client, device)
    # Assert
    assert signed_in_as(client) == str(user.pk)


def test_a_passkey_sign_in_goes_where_the_visitor_was_going(make_user):
    # Arrange
    device = user_with_passkey(make_user("pk-next"))
    # Act
    response = sign_in(browser(), device, extra={"next": "/apps/stats/"})
    # Assert
    assert response["Location"] == "/apps/stats/"


def test_a_passkey_sign_in_never_leaves_the_site(make_user):
    # Arrange
    device = user_with_passkey(make_user("pk-next-away"))
    # Act
    response = sign_in(browser(), device, extra={"next": "https://evil.example/"})
    # Assert
    assert "evil.example" not in response["Location"]


def test_remember_me_lasts_as_long_as_with_a_password(make_user, settings):
    # Arrange
    device = user_with_passkey(make_user("pk-remember"))
    client = browser()
    # Act
    sign_in(client, device, extra={"remember_me": "on"})
    # Assert
    assert client.session.get_expiry_age() == settings.REMEMBER_ME_SESSION_AGE


def test_without_remember_me_the_session_ends_with_the_browser(make_user):
    # Arrange
    device = user_with_passkey(make_user("pk-forget"))
    client = browser()
    # Act
    sign_in(client, device)
    # Assert
    assert client.session.get_expire_at_browser_close() is True


def test_the_sign_in_history_names_the_passkey(make_user):
    # Arrange
    user = make_user("pk-history")
    device = user_with_passkey(user)
    # Act
    sign_in(browser(), device)
    # Assert
    assert LoginHistory.objects.filter(user=user).first().login_method == "passkey"


def test_signing_in_over_another_session_keeps_nothing_of_it(make_user):
    # Arrange
    user = make_user("pk-over")
    device = user_with_passkey(user)
    client = browser(make_user("pk-over-before"))
    session = client.session
    session["left-behind"] = "x"
    session.save()
    # Act
    sign_in(client, device)
    # Assert
    assert (signed_in_as(client), "left-behind" in client.session) == (
        str(user.pk),
        False,
    )


# ── refusals at sign-in ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "lie",
    [
        {"origin": "https://evil.example"},
        {"origin": "https://dev.hub.example"},
        {"origin": "https://hub.example.evil.example"},
        {"origin": "http://hub.example"},
        {"origin": "https://hub.example:8443"},
        {"rp_id": "evil.example"},
        {"rp_id": "dev.hub.example"},
        {"verified": False},
        {"crossOrigin": True},
        {"topOrigin": "https://evil.example"},
    ],
    ids=lambda lie: "-".join(f"{k}={v}" for k, v in lie.items()),
)
def test_a_signed_answer_that_is_not_for_this_page_is_refused(make_user, lie):
    # Arrange
    device = user_with_passkey(make_user("pk-lie"))
    client = browser()
    # Act
    sign_in(client, device, **lie)
    # Assert
    assert signed_in_as(client) is None


def test_a_replayed_answer_is_refused(make_user):
    # Arrange: the same signed answer worked once in this browser
    device = user_with_passkey(make_user("pk-replay"))
    client = browser()
    answer = device.get(sign_in_options(client))
    post_credential(client, "mfa_login_webauthn", answer)
    client.logout()
    sign_in_options(client)
    # Act
    post_credential(client, "mfa_login_webauthn", answer)
    # Assert
    assert signed_in_as(client) is None


def test_an_answer_stolen_from_another_browser_is_refused(make_user):
    # Arrange
    device = user_with_passkey(make_user("pk-stolen"))
    answer = device.get(sign_in_options(browser()))
    thief = browser()
    sign_in_options(thief)
    # Act
    post_credential(thief, "mfa_login_webauthn", answer)
    # Assert
    assert signed_in_as(thief) is None


def test_a_removed_passkey_is_refused(make_user):
    # Arrange
    user = make_user("pk-removed")
    owner = browser(user)
    confirm_password(owner)
    device = add_passkey(owner)
    owner.post(
        reverse("mfa_remove_webauthn", kwargs={"pk": passkeys_of(user).get().pk})
    )
    client = browser()
    # Act
    sign_in(client, device)
    # Assert
    assert signed_in_as(client) is None


def test_a_passkey_does_not_sign_in_as_somebody_else(make_user):
    # Arrange: my passkey, with the victim named as its user
    victim = make_user("pk-victim")
    user_with_passkey(victim)
    mine = user_with_passkey(make_user("pk-mine"))
    client = browser()
    # Act
    sign_in(client, mine, user_handle=str(victim.pk).encode())
    # Assert
    assert signed_in_as(client) is None


def test_a_deactivated_account_is_refused(make_user):
    # Arrange
    user = make_user("pk-inactive")
    device = user_with_passkey(user)
    user.is_active = False
    user.save()
    client = browser()
    # Act
    sign_in(client, device)
    # Assert
    assert signed_in_as(client) is None


@pytest.mark.parametrize(
    "answer",
    [
        [],
        "x",
        {},
        {"id": "eA"},
        {"id": "eA", "rawId": "eA", "response": {"clientDataJSON": "e30"}},
        {"id": "eA", "rawId": "eA", "response": []},
    ],
)
def test_a_malformed_answer_goes_back_to_the_sign_in_page(answer):
    # Arrange
    client = browser()
    sign_in_options(client)
    # Act
    response = post_credential(client, "mfa_login_webauthn", answer)
    # Assert
    assert response["Location"] == reverse("auth_app:signin")


def test_an_answer_without_a_user_goes_back_to_the_sign_in_page(make_user):
    # Arrange
    device = user_with_passkey(make_user("pk-no-handle"))
    client = browser()
    answer = device.get(sign_in_options(client))
    del answer["response"]["userHandle"]
    # Act
    response = post_credential(client, "mfa_login_webauthn", answer)
    # Assert
    assert response["Location"] == reverse("auth_app:signin")


# ── second factor and re-authentication ─────────────────────────────────


def _password_step(client, username):
    return client.post(
        reverse("auth_app:signin"), {"username": username, "password": PASSWORD}
    )


def test_a_passkey_account_is_asked_for_more_than_the_password(make_user):
    # Arrange
    user_with_passkey(make_user("pk-2nd-asked"))
    client = browser()
    # Act
    response = _password_step(client, "pk-2nd-asked")
    # Assert
    assert (response["Location"], signed_in_as(client)) == (
        reverse("mfa_authenticate"),
        None,
    )


def test_a_passkey_completes_a_password_sign_in(make_user):
    # Arrange
    user = make_user("pk-2nd")
    device = user_with_passkey(user)
    client = browser()
    _password_step(client, "pk-2nd")
    options = page_options(client.get(reverse("mfa_authenticate")))
    # Act
    post_credential(client, "mfa_authenticate", device.get(options))
    # Assert
    assert signed_in_as(client) == str(user.pk)


@pytest.mark.parametrize(
    "lie", [{"verified": False}, {"origin": "https://dev.hub.example"}]
)
def test_a_wrong_second_factor_answer_is_refused(make_user, lie):
    # Arrange
    device = user_with_passkey(make_user("pk-2nd-lie"))
    client = browser()
    _password_step(client, "pk-2nd-lie")
    options = page_options(client.get(reverse("mfa_authenticate")))
    # Act
    post_credential(client, "mfa_authenticate", device.get(options, **lie))
    # Assert
    assert signed_in_as(client) is None


def test_somebody_elses_passkey_is_not_my_second_factor(make_user):
    # Arrange
    user_with_passkey(make_user("pk-2nd-mine"))
    other = user_with_passkey(make_user("pk-2nd-other"))
    client = browser()
    _password_step(client, "pk-2nd-mine")
    options = page_options(client.get(reverse("mfa_authenticate")))
    # Act
    post_credential(client, "mfa_authenticate", other.get(options))
    # Assert
    assert signed_in_as(client) is None


def test_the_code_page_offers_no_passkey_to_an_account_without_one(make_user):
    # Arrange
    TOTP.activate(make_user("pk-2nd-none"), generate_totp_secret())
    client = browser()
    _password_step(client, "pk-2nd-none")
    # Act
    html = client.get(reverse("mfa_authenticate")).content.decode()
    # Assert
    assert "data-passkey-form" not in html


def test_a_passkey_confirms_a_recent_sign_in(make_user):
    # Arrange
    user = make_user("pk-reauth")
    device = user_with_passkey(user)
    client = browser(user)
    options = page_options(client.get(reverse("mfa_reauthenticate_webauthn")))
    # Act
    post_credential(client, "mfa_reauthenticate_webauthn", device.get(options))
    # Assert
    assert client.get(reverse("mfa_add_webauthn")).status_code == 200


def test_a_refused_confirmation_stays_on_its_page(make_user):
    # Arrange
    user = make_user("pk-reauth-no")
    device = user_with_passkey(user)
    client = browser(user)
    options = page_options(client.get(reverse("mfa_reauthenticate_webauthn")))
    # Act
    response = post_credential(
        client, "mfa_reauthenticate_webauthn", device.get(options, verified=False)
    )
    # Assert
    assert response["Location"] == reverse("mfa_reauthenticate_webauthn")


# ── staff ───────────────────────────────────────────────────────────────


def test_a_staff_passkey_sign_in_opens_the_admin(make_user):
    # Arrange
    _, device = staff_with_app_and_passkey(make_user, "pk-staff")
    client = browser()
    sign_in(client, device)
    # Act
    response = client.get(ADMIN_INDEX)
    # Assert
    assert response.status_code == 200


def test_staff_are_refused_when_the_device_did_not_verify_the_person(make_user):
    # Arrange
    _, device = staff_with_app_and_passkey(make_user, "pk-staff-uv")
    client = browser()
    # Act
    sign_in(client, device, verified=False)
    # Assert
    assert signed_in_as(client) is None


def test_staff_without_the_app_enrol_it_before_anything_else(make_user):
    # Arrange: a member with a passkey becomes staff
    user = make_user("pk-staff-no-app")
    device = user_with_passkey(user)
    user.is_staff = True
    user.save()
    client = browser()
    sign_in(client, device)
    # Act
    response = client.get("/")
    # Assert
    assert response["Location"] == reverse("mfa_activate_totp")


def test_the_admin_itself_refuses_staff_without_the_app(make_user, settings):
    # Arrange: the admin gate alone, without StaffMFAMiddleware
    user = make_user("pk-staff-admin", is_superuser=False)
    device = user_with_passkey(user)
    user.is_staff = user.is_superuser = True
    user.save()
    settings.MIDDLEWARE = [
        m for m in settings.MIDDLEWARE if not m.endswith("StaffMFAMiddleware")
    ]
    client = browser()
    sign_in(client, device)
    # Act
    response = client.get(ADMIN_INDEX)
    # Assert
    assert response.status_code == 403


def test_staff_who_turn_the_app_off_enrol_again_at_once(make_user):
    # Arrange
    user, device = staff_with_app_and_passkey(make_user, "pk-staff-off")
    client = browser()
    sign_in(client, device)
    Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).delete()
    # Act
    response = client.get("/")
    # Assert
    assert response["Location"] == reverse("mfa_activate_totp")


@pytest.mark.parametrize(
    "url_name",
    ["mfa_add_webauthn", "mfa_view_recovery_codes", "mfa_deactivate_totp"],
)
def test_staff_manage_two_factor_only_after_the_second_step(make_user, url_name):
    # Arrange: password confirmed, second step not done
    user = make_user("pk-staff-manage", is_staff=True)
    TOTP.activate(user, generate_totp_secret())
    client = browser(user)
    confirm_password(client)
    # Act
    response = client.get(reverse(url_name))
    # Assert
    assert response["Location"].split("?")[0] == reverse("mfa_reauthenticate")


def test_staff_without_the_app_cannot_start_with_a_passkey(make_user):
    # Arrange
    client = browser(make_user("pk-staff-first", is_staff=True))
    confirm_password(client)
    # Act
    response = client.get(reverse("mfa_add_webauthn"))
    # Assert
    assert response["Location"] == reverse("mfa_activate_totp")


def test_a_staff_session_can_do_the_second_step_with_a_passkey(make_user):
    # Arrange
    user, device = staff_with_app_and_passkey(make_user, "pk-staff-step")
    client = browser(user)
    options = page_options(client.get(reverse("mfa_reauthenticate_webauthn")))
    post_credential(client, "mfa_reauthenticate_webauthn", device.get(options))
    # Act
    response = client.get(ADMIN_INDEX)
    # Assert
    assert response.status_code == 200


# ── the address ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "site_url, origin",
    [
        ("https://scitex.ai", "https://scitex.ai"),
        ("https://dev.scitex.ai/", "https://dev.scitex.ai"),
        ("https://SciTeX.ai:443", "https://scitex.ai"),
        ("https://hub.example:8443", "https://hub.example:8443"),
        ("http://localhost:8000", "http://localhost:8000"),
        ("http://127.0.0.1:8000", None),
        ("http://hub.example", None),
        ("", None),
    ],
)
def test_the_origin_is_the_configured_public_address(settings, site_url, origin):
    # Arrange
    settings.SITE_URL = site_url
    # Act
    found = passkey_origin()
    # Assert
    assert found == origin


@pytest.mark.parametrize(
    "headers",
    [
        {"HTTP_HOST": "evil.example"},
        {"HTTP_X_FORWARDED_HOST": "evil.example"},
        {"HTTP_X_FORWARDED_PROTO": "https", "HTTP_X_FORWARDED_PORT": "8443"},
    ],
)
def test_request_headers_do_not_choose_the_relying_party(headers):
    # Arrange
    client = Client(**{"HTTP_HOST": HOST, **headers})
    # Act
    options = sign_in_options(client)
    # Assert
    assert options["publicKey"]["rpId"] == HOST


@pytest.mark.parametrize(
    "host, offered",
    [
        ("hub.example", True),
        ("hub.example:443", True),
        ("www.hub.example", False),
        ("evil.example", False),
    ],
)
def test_passkeys_are_offered_only_on_their_own_address(host, offered):
    # Arrange
    request = RequestFactory().get("/", HTTP_HOST=host)
    # Act
    available = passkeys_available(request)
    # Assert
    assert available is offered


@pytest.mark.parametrize("host, offered", [(HOST, True), ("other.example", False)])
def test_the_sign_in_page_offers_the_button_only_there(host, offered):
    # Arrange
    client = Client(HTTP_HOST=host)
    # Act
    html = client.get(reverse("auth_app:signin")).content.decode()
    # Assert
    assert ('data-passkey-form="sign-in"' in html) is offered


def test_an_authenticator_app_still_works_where_passkeys_cannot(make_user, settings):
    # Arrange: a deployment whose address has no passkeys
    settings.SITE_URL = "http://127.0.0.1:8000"
    user = make_user("pk-app-only")
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    client = browser()
    _password_step(client, "pk-app-only")
    client.get(reverse("mfa_authenticate"))
    # Act
    client.post(reverse("mfa_authenticate"), {"code": totp_code(secret)})
    # Assert
    assert signed_in_as(client) == str(user.pk)


# ── the rest of the account ─────────────────────────────────────────────


def test_reset_two_factor_removes_the_passkeys(make_user):
    # Arrange
    user = make_user("pk-reset")
    user_with_passkey(user)
    # Act
    call_command("reset_two_factor", "pk-reset", "--yes")
    # Assert
    assert not Authenticator.objects.filter(user=user).exists()


def test_account_deletion_revokes_the_passkeys_first(make_user):
    # Arrange
    from apps.infra.accounts_app.services.account_deletion._artifacts import (
        _revoke_credentials,
    )

    user = make_user("pk-delete")
    user_with_passkey(user)
    # Act
    _revoke_credentials(user)
    # Assert
    assert not Authenticator.objects.filter(user=user).exists()


def _recovery_code(user) -> str:
    row = Authenticator.objects.get(user=user, type=Authenticator.Type.RECOVERY_CODES)
    return row.wrap().get_unused_codes()[0]


def test_account_switching_takes_a_recovery_code_from_a_passkey_account(make_user):
    # Arrange
    user = make_user("pk-switch")
    user_with_passkey(user)
    # Act
    accepted = verify_second_factor(user, _recovery_code(user))
    # Assert
    assert accepted is True


def test_account_switching_takes_a_recovery_code_only_once(make_user):
    # Arrange
    user = make_user("pk-switch-once")
    user_with_passkey(user)
    code = _recovery_code(user)
    verify_second_factor(user, code)
    # Act
    accepted = verify_second_factor(user, code)
    # Assert
    assert accepted is False


def test_account_switching_wants_the_app_when_there_is_one(make_user):
    # Arrange
    user, _ = staff_with_app_and_passkey(make_user, "pk-switch-staff")
    # Act
    accepted = verify_second_factor(user, _recovery_code(user))
    # Assert
    assert accepted is False


def test_a_guest_account_can_have_a_passkey(make_user):
    # Arrange
    from apps.infra.accounts_app.models import UserProfile

    user = make_user("pk-guest")
    UserProfile.objects.update_or_create(
        user=user, defaults={"account_type": UserProfile.ACCOUNT_GUEST}
    )
    # Act
    user_with_passkey(user)
    # Assert
    assert passkeys_of(user).count() == 1


def test_the_settings_are_in_japanese(make_user, compiled_catalogs):
    # Arrange
    client = browser(make_user("pk-ja"))
    client.cookies[django_settings.LANGUAGE_COOKIE_NAME] = "ja"
    # Act
    html = client.get(reverse("accounts_app:profile_edit")).content.decode()
    # Assert
    assert "パスキー（指紋・顔・画面ロック）" in html
