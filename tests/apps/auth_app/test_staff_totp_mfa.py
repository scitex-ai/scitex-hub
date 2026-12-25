"""TOTP two-factor authentication is REQUIRED for staff (allauth.mfa).

Policy under test (apps/infra/auth_app/mfa_policy.py, config/security_headers.py):

* an ordinary account signs in exactly as before -- no MFA stage;
* a staff account without a TOTP device is sent to enrolment from every page,
  the admin included;
* a staff account WITH a device is asked for the code by the hub's own sign-in
  view (allauth's MFA stage) and is not logged in until it is entered;
* the admin refuses a staff session that did not complete MFA in THIS session,
  even when the account owns a device;
* a valid TOTP code or an unused recovery code opens the admin; a wrong code
  does not.

Codes are computed from the device secret with the same RFC 6238 arithmetic an
authenticator app uses; allauth's verifier runs unmodified.
"""

from __future__ import annotations

import time

import pytest
from allauth.mfa import app_settings as mfa_settings
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import (
    SECRET_SESSION_KEY,
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
)
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.test import RequestFactory, override_settings
from django.urls import reverse

PASSWORD = "Mfa-Probe-Passw0rd!"  # pragma: allowlist secret
ADMIN_INDEX = "/" + settings.ADMIN_URL_PATH


def _totp_code(secret: str) -> str:
    """The code an authenticator app shows right now for ``secret``."""
    counter = int(time.time()) // mfa_settings.TOTP_PERIOD
    return format_hotp_value(hotp_value(secret, counter))


def _wrong_code(secret: str) -> str:
    """A 6-digit code that is valid for NO counter in the tolerance window."""
    counter = int(time.time()) // mfa_settings.TOTP_PERIOD
    window = {
        format_hotp_value(hotp_value(secret, counter + i))
        for i in range(
            -mfa_settings.TOTP_TOLERANCE - 1, mfa_settings.TOTP_TOLERANCE + 2
        )
    }
    return next(c for c in (f"{n:06d}" for n in range(1000000)) if c not in window)


def _make_user(django_user_model, username, *, staff=False, superuser=False):
    return django_user_model.objects.create_user(
        username=username,
        email=f"{username}@example.com",
        password=PASSWORD,
        is_staff=staff or superuser,
        is_superuser=superuser,
    )


def _enrol(user) -> tuple[str, list[str]]:
    """Give ``user`` a TOTP device and recovery codes; return (secret, codes)."""
    secret = generate_totp_secret()
    TOTP.activate(user, secret)
    codes = RecoveryCodes.activate(user).get_unused_codes()
    return secret, codes


def _sign_in(client, username, **extra):
    payload = {"username": username, "password": PASSWORD, **extra}
    return client.post(reverse("auth_app:signin"), payload)


def _logged_in_user_id(client):
    return client.session.get(SESSION_KEY)


# ── ordinary accounts: unchanged ────────────────────────────────────────


@pytest.mark.django_db
def test_non_staff_sign_in_is_unchanged(client, django_user_model):
    # Arrange
    from apps.infra.auth_app.onboarding import resolve_post_login_url

    user = _make_user(django_user_model, "mfa-plain")
    expected = resolve_post_login_url(user, None, RequestFactory().get("/"))

    # Act
    response = _sign_in(client, "mfa-plain")

    # Assert: logged in at once, sent where the funnel says, no MFA stage
    assert (response.status_code, response["Location"], _logged_in_user_id(client)) == (
        302,
        expected,
        str(user.pk),
    )


@pytest.mark.django_db
def test_non_staff_without_mfa_is_never_sent_to_enrolment(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-plain-browse")
    client.force_login(user)

    # Act
    response = client.get(reverse("auth_app:signin"))

    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
def test_non_staff_wrong_password_is_still_the_generic_error(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-plain-wrong")

    # Act
    response = client.post(
        reverse("auth_app:signin"),
        {"username": "mfa-plain-wrong", "password": "not-the-password"},
    )

    # Assert
    assert (response.status_code, _logged_in_user_id(client)) == (200, None)


# ── staff without a device: enrolment first ─────────────────────────────


@pytest.mark.django_db
def test_staff_without_totp_is_redirected_to_enrolment(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-new", staff=True)
    _sign_in(client, "mfa-staff-new")

    # Act
    response = client.get("/")

    # Assert
    assert (response.status_code, response["Location"]) == (
        302,
        reverse("mfa_activate_totp"),
    )


@pytest.mark.django_db
def test_staff_without_totp_is_blocked_from_the_admin(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-admin", staff=True)
    _sign_in(client, "mfa-staff-admin")

    # Act
    response = client.get(ADMIN_INDEX)

    # Assert
    assert (response.status_code, response["Location"]) == (
        302,
        reverse("mfa_activate_totp"),
    )


@pytest.mark.django_db
def test_superuser_without_totp_is_redirected_to_enrolment(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-super-new", superuser=True)
    _sign_in(client, "mfa-super-new")

    # Act
    response = client.get("/")

    # Assert
    assert response["Location"] == reverse("mfa_activate_totp")


@pytest.mark.django_db
def test_staff_without_totp_gets_json_403_on_the_api(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-api", staff=True)
    _sign_in(client, "mfa-staff-api")

    # Act
    response = client.get("/api/does-not-matter/")

    # Assert
    assert (response.status_code, response.json()["error"]) == (403, "mfa_required")


def _reauthenticate_with_password(client):
    """allauth's own rule: TOTP activation needs a fresh password check."""
    client.post(reverse("account_reauthenticate"), {"password": PASSWORD})


@pytest.mark.django_db
def test_enrolment_asks_for_the_password_again_first(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-pw", staff=True)
    _sign_in(client, "mfa-staff-pw")

    # Act
    response = client.get(reverse("mfa_activate_totp"))

    # Assert: the re-authentication page is reachable, not looped to enrolment
    target = response["Location"].split("?")[0]
    assert (target, client.get(target).status_code) == (
        reverse("account_reauthenticate"),
        200,
    )


@pytest.mark.django_db
def test_enrolment_page_itself_is_reachable(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-page", staff=True)
    _sign_in(client, "mfa-staff-page")
    _reauthenticate_with_password(client)

    # Act
    response = client.get(reverse("mfa_activate_totp"))

    # Assert
    assert response.status_code == 200
    assert b"one-time-code" in response.content
    assert b'id="setup-key"' in response.content
    assert b"data:image" in response.content
    assert b"SciTeX Hub" in response.content


@pytest.mark.django_db
def test_enrolling_totp_opens_the_admin_in_the_same_session(
    client, django_user_model, django_capture_on_commit_callbacks
):
    # Arrange
    _make_user(django_user_model, "mfa-staff-enrol", staff=True)
    _sign_in(client, "mfa-staff-enrol")
    _reauthenticate_with_password(client)
    client.get(reverse("mfa_activate_totp"))
    secret = client.session[SECRET_SESSION_KEY]

    # Act: allauth sends authenticator_added from transaction.on_commit; here
    # the callbacks run when the block exits, i.e. AFTER the response saved
    # the session -- the receiver must persist its record regardless.
    with django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("mfa_activate_totp"), {"code": _totp_code(secret)})
    response = client.get(ADMIN_INDEX)

    # Assert
    assert response.status_code == 200


# ── staff with a device: the code is asked for at sign-in ──────────────


@pytest.mark.django_db
def test_staff_with_totp_is_asked_for_the_code_and_not_yet_logged_in(
    client, django_user_model
):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-stage", staff=True)
    _enrol(user)

    # Act
    response = _sign_in(client, "mfa-staff-stage")

    # Assert
    assert (response.status_code, response["Location"], _logged_in_user_id(client)) == (
        302,
        reverse("mfa_authenticate"),
        None,
    )


@pytest.mark.django_db
def test_staff_with_totp_but_no_code_this_session_is_blocked_from_admin(
    client, django_user_model
):
    # Arrange: logged in by a path that skipped the MFA stage
    user = _make_user(django_user_model, "mfa-staff-skip", staff=True)
    _enrol(user)
    client.force_login(user)

    # Act
    response = client.get(ADMIN_INDEX)

    # Assert: sent to MFA re-authentication, returning to the admin
    assert (response.status_code, response["Location"].split("?")[0]) == (
        302,
        reverse("mfa_reauthenticate"),
    )


@pytest.mark.django_db
def test_admin_refuses_a_non_mfa_staff_session_without_the_redirect_gate(
    client, django_user_model
):
    # Arrange: the admin gate must hold on its own, without StaffMFAMiddleware
    user = _make_user(django_user_model, "mfa-staff-nogate", staff=True)
    _enrol(user)
    client.force_login(user)
    middleware = [
        m
        for m in settings.MIDDLEWARE
        if not m.endswith("mfa_policy.StaffMFAMiddleware")
    ]

    # Act
    with override_settings(MIDDLEWARE=middleware):
        response = client.get(ADMIN_INDEX)

    # Assert
    assert response.status_code == 403


@pytest.mark.django_db
def test_staff_after_a_valid_totp_code_reaches_the_admin(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-ok", staff=True)
    secret, _ = _enrol(user)
    _sign_in(client, "mfa-staff-ok")

    # Act
    client.post(reverse("mfa_authenticate"), {"code": _totp_code(secret)})
    response = client.get(ADMIN_INDEX)

    # Assert
    assert (_logged_in_user_id(client), response.status_code) == (str(user.pk), 200)


@pytest.mark.django_db
def test_wrong_totp_code_is_rejected(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-bad", staff=True)
    secret, _ = _enrol(user)
    _sign_in(client, "mfa-staff-bad")

    # Act
    response = client.post(reverse("mfa_authenticate"), {"code": _wrong_code(secret)})
    admin = client.get(ADMIN_INDEX)

    # Assert: form re-rendered, nobody logged in, admin still hidden
    assert (response.status_code, _logged_in_user_id(client), admin.status_code) == (
        200,
        None,
        404,
    )


@pytest.mark.django_db
def test_recovery_code_works_at_sign_in(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-rc", staff=True)
    _, codes = _enrol(user)
    _sign_in(client, "mfa-staff-rc")

    # Act
    client.post(reverse("mfa_authenticate"), {"code": codes[0]})
    response = client.get(ADMIN_INDEX)

    # Assert
    assert (_logged_in_user_id(client), response.status_code) == (str(user.pk), 200)


@pytest.mark.django_db
def test_a_used_recovery_code_is_refused(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-rc2", staff=True)
    _, codes = _enrol(user)
    _sign_in(client, "mfa-staff-rc2")
    client.post(reverse("mfa_authenticate"), {"code": codes[0]})
    client.get(reverse("auth_app:logout"))
    _sign_in(client, "mfa-staff-rc2")

    # Act
    client.post(reverse("mfa_authenticate"), {"code": codes[0]})

    # Assert
    assert _logged_in_user_id(client) is None


@pytest.mark.django_db
def test_mfa_reauthentication_opens_the_admin(client, django_user_model):
    # Arrange: a staff session from a path that skipped the MFA stage
    user = _make_user(django_user_model, "mfa-staff-reauth", staff=True)
    secret, _ = _enrol(user)
    client.force_login(user)

    # Act
    client.post(reverse("mfa_reauthenticate"), {"code": _totp_code(secret)})
    response = client.get(ADMIN_INDEX)

    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
def test_sign_in_return_target_survives_the_mfa_stage(client, django_user_model):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-next", staff=True)
    secret, _ = _enrol(user)
    _sign_in(client, "mfa-staff-next", next="/apps/stats/")

    # Act
    response = client.post(reverse("mfa_authenticate"), {"code": _totp_code(secret)})

    # Assert
    assert (response.status_code, response["Location"]) == (302, "/apps/stats/")


@pytest.mark.django_db
def test_remember_me_unticked_stays_a_browser_session_through_mfa(
    client, django_user_model
):
    # Arrange
    user = _make_user(django_user_model, "mfa-staff-session", staff=True)
    secret, _ = _enrol(user)
    _sign_in(client, "mfa-staff-session")

    # Act
    client.post(reverse("mfa_authenticate"), {"code": _totp_code(secret)})

    # Assert
    assert client.session.get_expire_at_browser_close() is True


@pytest.mark.django_db
def test_non_staff_who_enabled_totp_is_asked_for_the_code(client, django_user_model):
    # Arrange: MFA stays optional for ordinary accounts, but once enabled it
    # is honoured by the hub's sign-in exactly as allauth's own login would
    user = _make_user(django_user_model, "mfa-plain-totp")
    _enrol(user)

    # Act
    response = _sign_in(client, "mfa-plain-totp")

    # Assert
    assert (response["Location"], _logged_in_user_id(client)) == (
        reverse("mfa_authenticate"),
        None,
    )


# ── a password alone never mints a staff token ─────────────────────────


@pytest.mark.django_db
def test_staff_password_does_not_mint_a_jwt(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-jwt", staff=True)

    # Act
    response = client.post(
        reverse("token_obtain_pair"),
        {"username": "mfa-staff-jwt", "password": PASSWORD},
        content_type="application/json",
    )

    # Assert
    assert (response.status_code, "access" in response.json()) == (401, False)


@pytest.mark.django_db
def test_staff_password_does_not_mint_a_cli_key(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-cli", staff=True)

    # Act
    response = client.post(
        "/api/me/token/",
        {"username": "mfa-staff-cli", "password": PASSWORD},
        content_type="application/json",
    )

    # Assert
    assert (response.status_code, "token" in response.json()) == (401, False)


@pytest.mark.django_db
def test_member_password_still_mints_a_jwt(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-plain-jwt")

    # Act
    response = client.post(
        reverse("token_obtain_pair"),
        {"username": "mfa-plain-jwt", "password": PASSWORD},
        content_type="application/json",
    )

    # Assert
    assert (response.status_code, "access" in response.json()) == (200, True)


# ── operator recovery: lost device and lost recovery codes ─────────────


@pytest.mark.django_db
def test_reset_two_factor_sends_staff_back_to_enrolment(client, django_user_model):
    # Arrange
    from allauth.mfa.models import Authenticator
    from django.core.management import call_command

    user = _make_user(django_user_model, "mfa-staff-lost", staff=True)
    _enrol(user)

    # Act
    call_command("reset_two_factor", "mfa-staff-lost", "--yes")
    _sign_in(client, "mfa-staff-lost")
    response = client.get("/")

    # Assert: no authenticator left; sign-in works and leads to enrolment
    assert (
        Authenticator.objects.filter(user=user).exists(),
        _logged_in_user_id(client),
        response["Location"],
    ) == (False, str(user.pk), reverse("mfa_activate_totp"))


@pytest.mark.django_db
def test_staff_with_an_unverified_address_still_reaches_the_code_step(
    client, django_user_model
):
    # Arrange: ACCOUNT_EMAIL_VERIFICATION is mandatory, but this account has
    # no verified EmailAddress row (created before verification was required)
    from allauth.account.models import EmailAddress

    user = _make_user(django_user_model, "mfa-staff-unverified", staff=True)
    EmailAddress.objects.filter(user=user).delete()
    _enrol(user)

    # Act
    response = _sign_in(client, "mfa-staff-unverified")

    # Assert: the TOTP prompt, not a verification dead end
    assert (response.status_code, response["Location"]) == (
        302,
        reverse("mfa_authenticate"),
    )


@pytest.mark.django_db
def test_a_background_request_never_redraws_the_enrolment_secret(
    client, django_user_model
):
    # Arrange: the enrolment page is open with its secret in the session
    _make_user(django_user_model, "mfa-staff-bg", staff=True)
    _sign_in(client, "mfa-staff-bg")
    _reauthenticate_with_password(client)
    client.get(reverse("mfa_activate_totp"))
    secret = client.session[SECRET_SESSION_KEY]

    # Act: a script on the page polls something (EventSource / fetch)
    response = client.get("/", HTTP_SEC_FETCH_MODE="cors")

    # Assert: refused without a redirect, and the secret is unchanged
    assert (response.status_code, client.session[SECRET_SESSION_KEY]) == (
        403,
        secret,
    )


@pytest.mark.django_db
def test_a_page_load_is_still_sent_to_enrolment(client, django_user_model):
    # Arrange
    _make_user(django_user_model, "mfa-staff-nav", staff=True)
    _sign_in(client, "mfa-staff-nav")

    # Act
    response = client.get("/", HTTP_SEC_FETCH_MODE="navigate")

    # Assert
    assert (response.status_code, response["Location"]) == (
        302,
        reverse("mfa_activate_totp"),
    )


@pytest.mark.django_db
@pytest.mark.parametrize("at_qr", [False, True])
def test_staff_can_exit_setup_before_or_after_password(
    client, django_user_model, at_qr
):
    _make_user(django_user_model, "mfa-staff-exit", staff=True)
    _sign_in(client, "mfa-staff-exit")
    if at_qr:
        _reauthenticate_with_password(client)
    page = client.get(reverse("mfa_activate_totp"), follow=True)
    assert page.status_code == 200
    markup = page.content.decode()
    signout = reverse("auth_app:logout")
    assert f'<form method="post" action="{signout}">' in markup
    assert (
        "csrfmiddlewaretoken"
        in markup.split(f'action="{signout}">')[1].split("</form>")[0]
    )
    if not at_qr:
        assert "1 of 3" in markup or "1 / 3" in markup
    response = client.post(signout)
    assert response.status_code == 302
    assert response["Location"] == "/"
    assert "_auth_user_id" not in client.session
    assert SECRET_SESSION_KEY not in client.session


@pytest.mark.django_db
def test_the_second_step_says_who_signs_in_and_which_entry_to_use(
    client, django_user_model
):
    # Arrange
    admin = _make_user(django_user_model, "su-entry", superuser=True)
    _enrol(admin)
    _sign_in(client, "su-entry")
    # Act
    page = client.get(
        reverse("mfa_authenticate"), headers={"Accept-Language": "en"}
    ).content.decode()
    # Assert
    assert ("<strong>su-entry</strong>" in page, "use the entry “SciTeX" in page) == (
        True,
        True,
    )
