"""Secrets never land in the error store.

Plants secrets everywhere an error can carry them -- log message, exception
args, stack, request query, settings values, home paths -- pushes them through
the real handler into the real tables, then scans EVERY text column of every
stored row. The assertion is on the database, not on the scrubber's return
value, so a code path that bypasses the scrubber fails here too.
"""

from __future__ import annotations

import pytest
from django.test import RequestFactory

from .conftest import fake_user

pytestmark = pytest.mark.django_db

# Test-only values shaped like real secrets. None is a real credential.
DB_PASSWORD = "pw-Ae3xQ9vL2mK7"  # pragma: allowlist secret
API_TOKEN = "tok-Zr81LmQp00Xy"  # pragma: allowlist secret
SETTINGS_SECRET = "settings-secret-9F3kQ2xV7mL1pR"  # pragma: allowlist secret
BEARER = "beArErT0kenValue123456"  # pragma: allowlist secret
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NSJ9.c2lnbmF0dXJlLXZhbHVl"
GITHUB = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
STX_KEY = "stx_" + "live_9a8b7c6d5e4f3a2b"
QUERY_TOKEN = "qtok-77Hh66Gg55Ff"  # pragma: allowlist secret
DICT_SECRET = "dict-pass-Ww12Ee34"  # pragma: allowlist secret
PEM_BODY = "MIIEowIBAAKCAQEAexamplekeymaterialonly"
HOME_USER = "alice-private-name"

PLANTED = (
    DB_PASSWORD,
    API_TOKEN,
    SETTINGS_SECRET,
    BEARER,
    JWT,
    GITHUB,
    STX_KEY,
    QUERY_TOKEN,
    DICT_SECRET,
    PEM_BODY,
    HOME_USER,
)


def _stored_text() -> str:
    """Every text value of every row the store holds, concatenated."""
    from apps.infra.errors_app.models import ErrorEvent, ErrorGroup

    chunks = []
    for model in (ErrorGroup, ErrorEvent):
        for row in model.objects.values():
            chunks.extend(str(value) for value in row.values())
    return "\n".join(chunks)


def _leaks(text: str) -> list[str]:
    return [secret for secret in PLANTED if secret in text]


@pytest.fixture
def secret_setting(store_settings):
    from apps.infra.errors_app import scrub

    store_settings.SCITEX_HUB_EXAMPLE_API_TOKEN = SETTINGS_SECRET
    scrub.reset_setting_literals()
    yield SETTINGS_SECRET


class _LeakyError(Exception):
    pass


def _fail_with_secrets():
    config = {"password": DICT_SECRET, "host": "db"}
    raise _LeakyError(
        f"connect to postgres://hub:{DB_PASSWORD}@db:5432/hub failed; "
        f"api_key={API_TOKEN} header Authorization: Bearer {BEARER} "
        f"config={config!r} jwt {JWT} gh {GITHUB} key {STX_KEY} "
        f"value {SETTINGS_SECRET} in /home/{HOME_USER}/proj/x.py\n"
        f"-----BEGIN RSA PRIVATE KEY-----\n{PEM_BODY}\n-----END RSA PRIVATE KEY-----"
    )


def test_secrets_planted_everywhere_never_reach_any_stored_column(
    capture, secret_setting
):
    # Arrange
    from apps.infra.errors_app.context import reset_request, set_request

    request = RequestFactory().get(f"/api/v1/things/?token={QUERY_TOKEN}")
    request.user = fake_user(5)
    token = set_request(request)
    # Act
    try:
        try:
            _fail_with_secrets()
        except _LeakyError:
            capture.exception(
                "request failed token=%s password=%s at /home/%s/x",
                API_TOKEN,
                DB_PASSWORD,
                HOME_USER,
            )
        capture.error("plain log with secret %s and bearer %s", SETTINGS_SECRET, BEARER)
    finally:
        reset_request(token)
    # Assert
    stored = _stored_text()
    # non-empty first, so an empty store cannot pass vacuously
    assert (bool(stored), _leaks(stored)) == (True, [])


def test_mail_bodies_carry_no_secrets(capture, secret_setting):
    # Arrange
    from django.core import mail

    # Act
    try:
        _fail_with_secrets()
    except _LeakyError:
        capture.exception("failed")
    # Assert
    bodies = [m.subject + "\n" + m.body for m in mail.outbox]
    assert (len(bodies), _leaks("\n".join(bodies))) == (1, [])


def test_masking_keeps_the_message_debuggable():
    # Arrange
    from apps.infra.errors_app.scrub import scrub_text

    # Act
    out = scrub_text(f"connect to postgres://hub:{DB_PASSWORD}@db/hub refused")
    # Assert
    assert out == "connect to postgres://[Filtered]@db/hub refused"


def test_sensitive_mapping_keys_lose_their_values():
    # Arrange
    from apps.infra.errors_app.scrub import scrub_mapping

    # Act
    out = scrub_mapping(
        {"HTTP_COOKIE": "sessionid=x", "nested": {"api_key": API_TOKEN}, "n": 3}
    )
    # Assert
    assert out == {
        "HTTP_COOKIE": "[Filtered]",
        "nested": {"api_key": "[Filtered]"},
        "n": 3,
    }


def test_home_paths_lose_the_username():
    # Arrange
    from apps.infra.errors_app.scrub import scrub_text

    # Act
    out = scrub_text(f'File "/home/{HOME_USER}/proj/a.py", line 3')
    # Assert
    assert out == 'File "~/proj/a.py", line 3'


def test_ordinary_words_are_not_masked():
    # Arrange
    from apps.infra.errors_app.scrub import scrub_text

    message = "Base container NOT FOUND: checked /app/singularity/scitex.sif"
    # Act
    out = scrub_text(message)
    # Assert
    assert out == message
