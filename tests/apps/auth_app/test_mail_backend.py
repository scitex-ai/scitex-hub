"""No mail leaves for an address that cannot exist; the others get theirs."""

import logging

import pytest
from django.core import mail
from django.core.mail import EmailMessage, send_mail

from apps.infra.auth_app import mail_backend
from apps.infra.auth_app.internal_accounts import is_undeliverable_email
from apps.infra.auth_app.mail_delivery import SUPPRESSED_INTERNAL, deliver


@pytest.fixture(autouse=True)
def _the_hubs_backend(settings):
    settings.EMAIL_BACKEND = mail_backend.PATH
    settings.EMAIL_BACKEND_BEHIND = "django.core.mail.backends.locmem.EmailBackend"


def _send(*to, **more):
    message = EmailMessage("s", "b", "Hub <no-reply@hub.test-domain.jp>", to, **more)
    return message.send()


@pytest.mark.parametrize(
    "address",
    [
        "a@example.com",
        "a@mail.example.org",
        "a@example.net",
        "a@nowhere.invalid",
        "a@invalid.example",
        "a@site.test",
        "a@localhost",
        "a@printer.local",
        "a@visitor.scitex.local",
        "Somebody <A@EXAMPLE.COM>",
    ],
)
def test_such_an_address_is_undeliverable(address):
    # Arrange
    expected = True
    # Act
    found = is_undeliverable_email(address)
    # Assert
    assert found is expected


@pytest.mark.parametrize(
    "address", ["a@gmail.com", "a@my-example.com", "a@test.ac.jp", "a@local.jp", ""]
)
def test_a_real_address_is_not(address):
    # Arrange
    expected = False
    # Act
    found = is_undeliverable_email(address)
    # Assert
    assert found is expected


def test_nothing_is_handed_on_for_an_address_that_cannot_exist():
    # Arrange
    address = "a@example.com"
    # Act
    _send(address)
    # Assert
    assert mail.outbox == []


def test_such_a_mail_counts_as_handled():
    # Arrange
    address = "a@example.com"
    # Act
    handled = _send(address)
    # Assert
    assert handled == 1


def test_the_real_ones_of_a_mixed_list_get_the_mail():
    # Arrange
    more = {"cc": ["c@nowhere.invalid"], "bcc": ["d@univ.ac.jp"]}
    # Act
    _send("a@example.com", "b@univ.ac.jp", **more)
    # Assert
    assert mail.outbox[0].recipients() == ["b@univ.ac.jp", "d@univ.ac.jp"]


def test_the_senders_message_keeps_its_own_list():
    # Arrange
    message = EmailMessage("s", "b", "no-reply@x.jp", ["a@example.com", "b@x.jp"])
    # Act
    message.send()
    # Assert
    assert message.to == ["a@example.com", "b@x.jp"]


def test_the_log_names_the_domain_only(caplog):
    # Arrange
    caplog.set_level(logging.INFO, logger=mail_backend.__name__)
    # Act
    _send("somebody@example.com")
    # Assert
    assert [(m.count("example.com") > 0, "somebody" in m) for m in caplog.messages] == [
        (True, False)
    ]


def test_the_message_id_is_of_the_senders_domain():
    # Arrange
    address = "b@univ.ac.jp"
    # Act
    _send(address)
    # Assert
    assert mail.outbox[0].message()["Message-ID"].endswith("@hub.test-domain.jp>")


@pytest.mark.django_db
def test_a_recorded_send_says_that_nothing_was_sent():
    # Arrange
    def send():
        return send_mail("s", "b", None, ["a@example.com"])

    # Act
    result = deliver(send, purpose="signup", recipient="a@example.com")
    # Assert
    assert result.reason == SUPPRESSED_INTERNAL


def test_every_deployment_uses_it():
    # Arrange
    from config.settings import settings_email

    # Act
    backend = settings_email.EMAIL_BACKEND
    # Assert
    assert backend == mail_backend.PATH
