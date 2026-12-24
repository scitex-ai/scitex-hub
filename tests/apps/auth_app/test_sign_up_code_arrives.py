"""One press sends one code, every mail holds a code that works, and the page helps."""

import json
import re

import pytest
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from apps.infra.auth_app import pending_signup
from apps.infra.auth_app.models import (
    CODE_VALIDITY,
    EmailVerification,
    MailDeliveryAttempt,
    PendingSignup,
)

SIGNUP, PAGE = "/auth/signup/", "/auth/verify-email/"
RESEND, VERIFY = "/auth/api/resend-otp/", "/auth/api/verify-email/"
FIRST, SECOND = "first@univ.ac.jp", "second@univ.ac.jp"


@pytest.fixture(autouse=True)
def _nothing_counted_yet(db):
    cache.clear()


def _sign_up(client, email=FIRST, username="newcomer", password="Gx7-quiet-harbour-42"):
    fields = {"email": email, "username": username, "password": password}
    return client.post(SIGNUP, {**fields, "agree_terms": "on"})


def _post(client, address, **data):
    return client.post(address, json.dumps(data), content_type="application/json")


def _code(message):
    return re.search(r"\b\d{6}\b", message.body)[0]


def _later():
    """The wait between two codes is over; what was counted stays."""
    for email in (FIRST, SECOND):
        cache.delete(pending_signup._wait_key(email))


def test_the_form_pressed_twice_sends_one_mail(client):
    # Arrange
    _sign_up(client)
    # Act
    _sign_up(client)
    # Assert
    assert len(mail.outbox) == 1


def test_send_again_right_after_the_sign_up_sends_nothing(client):
    # Arrange
    _sign_up(client)
    # Act
    _post(client, RESEND, email=FIRST)
    # Assert
    assert len(mail.outbox) == 1


def test_send_again_says_how_long_to_wait(client):
    # Arrange
    _sign_up(client)
    # Act
    answer = _post(client, RESEND, email=FIRST).json()
    # Assert
    assert 0 < answer["wait_seconds"] <= pending_signup.RESEND_WAIT_SECONDS


def test_after_the_wait_one_press_sends_one_mail(client):
    # Arrange
    _sign_up(client)
    _later()
    # Act
    _post(client, RESEND, email=FIRST)
    # Assert
    assert len(mail.outbox) == 2


def test_the_code_of_the_earlier_mail_works_after_a_later_one(client):
    # Arrange
    _sign_up(client)
    _later()
    _post(client, RESEND, email=FIRST)
    # Act
    answer = _post(client, VERIFY, email=FIRST, otp_code=_code(mail.outbox[0]))
    # Assert
    assert answer.json()["success"] is True


def test_a_code_sent_again_counts_its_wrong_guesses_on(client):
    # Arrange
    _sign_up(client)
    wrong = "111111" if _code(mail.outbox[0]) != "111111" else "222222"
    _post(client, VERIFY, email=FIRST, otp_code=wrong)
    _later()
    # Act
    _post(client, RESEND, email=FIRST)
    # Assert
    assert EmailVerification.objects.get(email=FIRST).attempts == 1


def test_sending_a_code_again_does_not_lengthen_its_life(client):
    # Arrange
    _sign_up(client)
    end = EmailVerification.objects.get(email=FIRST).expires_at
    _later()
    # Act
    _post(client, RESEND, email=FIRST)
    # Assert
    assert EmailVerification.objects.get(email=FIRST).expires_at == end


def test_a_code_near_its_end_is_replaced_by_a_new_one(client):
    # Arrange
    _sign_up(client)
    nearly = timezone.now() + CODE_VALIDITY / 3
    EmailVerification.objects.filter(email=FIRST).update(expires_at=nearly)
    _later()
    # Act
    _post(client, RESEND, email=FIRST)
    # Assert
    assert EmailVerification.objects.get(email=FIRST).expires_at > nearly


def test_a_code_that_does_not_work_points_to_the_newest_mail(client):
    # Arrange
    _sign_up(client)
    wrong = "111111" if _code(mail.outbox[0]) != "111111" else "222222"
    # Act
    answer = _post(client, VERIFY, email=FIRST, otp_code=wrong)
    # Assert
    assert "newest mail" in answer.json()["error"]


@pytest.mark.parametrize("known", [True, False])
def test_asking_too_often_is_said_whether_or_not_there_is_an_account(client, known):
    # Arrange
    if known:
        _sign_up(client)
    for _ in range(pending_signup.RESENDS_ALLOWED_PER_WINDOW + 1):
        _later()
        answer = _post(client, RESEND, email=FIRST)
    # Act
    data = answer.json()
    # Assert
    assert (data["success"], "write to us" in data["error"]) == (False, True)


def test_the_sign_up_moves_to_the_corrected_address(client):
    # Arrange
    _sign_up(client)
    # Act
    client.post(f"{PAGE}?email={FIRST}", {"email": SECOND})
    # Assert
    assert [m.to for m in mail.outbox] == [[FIRST], [SECOND]]


def test_the_corrected_address_finishes_the_same_account(client):
    # Arrange
    _sign_up(client)
    client.post(f"{PAGE}?email={FIRST}", {"email": SECOND})
    # Act
    _post(client, VERIFY, email=SECOND, otp_code=_code(mail.outbox[1]))
    # Assert
    assert list(User.objects.values_list("username", "email", "is_active")) == [
        ("newcomer", SECOND, True)
    ]


def test_going_back_to_the_form_with_another_address_moves_it_too(client):
    # Arrange
    _sign_up(client)
    # Act
    _sign_up(client, email=SECOND)
    # Assert
    assert PendingSignup.objects.get().email == SECOND


def test_another_browser_cannot_move_a_sign_up(client):
    # Arrange
    from django.test import Client

    _sign_up(client)
    # Act
    Client().post(f"{PAGE}?email={FIRST}", {"email": SECOND})
    # Assert
    assert PendingSignup.objects.get().email == FIRST


def test_an_address_that_is_taken_gets_no_mail_and_the_usual_answer(client):
    # Arrange
    User.objects.create_user("somebody", email=SECOND)
    _sign_up(client)
    # Act
    answer = client.post(f"{PAGE}?email={FIRST}", {"email": SECOND})
    # Assert
    assert (len(mail.outbox), answer["Location"]) == (
        1,
        f"{PAGE}?email=second%40univ.ac.jp",
    )


@pytest.mark.parametrize(
    "part",
    [FIRST, "no-reply@", "spam folder", "Wrong address? Change it", "/contact/"],
)
def test_the_page_says_where_the_mail_is_and_what_to_do(client, part):
    # Arrange
    address = f"{PAGE}?email={FIRST}"
    # Act
    page = client.get(address).content.decode()
    # Assert
    assert part in page


def test_the_page_asks_about_a_near_miss(client):
    # Arrange
    address = f"{PAGE}?email=a@gmial.com"
    # Act
    page = client.get(address).content.decode()
    # Assert
    assert 'name="email" value="a@gmail.com"' in page


@pytest.mark.parametrize("reason, told", [("login refused", True), ("sent", False)])
def test_the_page_says_when_our_mail_does_not_work(client, reason, told):
    # Arrange
    MailDeliveryAttempt.objects.create(
        purpose="signup", ok=not told, reason=reason, tries=1
    )
    # Act
    page = client.get(f"{PAGE}?email={FIRST}").content.decode()
    # Assert
    assert ("data-mail-is-down" in page) is told


def test_the_contact_form_opens_with_the_reason(client):
    # Arrange
    address = f"/contact/?about=sign-up-code&email={FIRST}"
    # Act
    form = client.get(address).context["form"]
    # Assert
    assert (form["email"], "code" in form["request"]) == (FIRST, True)


def test_the_code_is_in_the_subject(client):
    # Arrange
    _sign_up(client)
    # Act
    message = mail.outbox[0]
    # Assert
    assert _code(message) in message.subject


def test_the_mail_has_one_link(client):
    # Arrange
    _sign_up(client)
    # Act
    html = mail.outbox[0].alternatives[0][0]
    # Assert
    assert html.count("<a ") == 1


def test_somebody_who_changes_the_address_of_an_account_can_have_it_sent_again(client):
    # Arrange
    user = User.objects.create_user("settled", email=FIRST)
    client.force_login(user)
    session = client.session
    session["pending_email_change"] = {"new_email": SECOND, "user_id": user.pk}
    session.save()
    # Act
    _post(client, RESEND, email=SECOND)
    # Assert
    assert [m.to for m in mail.outbox] == [[SECOND]]
