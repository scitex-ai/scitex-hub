#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scitex-security's keeper console, mounted at /security/keeper/.

The operator approves fleet secret grants on /security/keeper/review/
(scitex-security docs/keeper-web-approval.md). What the hub owns, and what
these tests pin:

* the app is installed and its URLs are mounted, sign-in first;
* nobody but an active superuser sees anything (a staff account included);
* with no relay configured the page says "Keeper not connected" instead of
  the package's bare 503 text, and the site keeps working;
* with a keeper reachable, the superuser gets the package's queue, and the
  request that reaches the keeper carries the operator label;
* the menu link shows for superusers only.

The "reachable keeper" is a Unix socket this test serves, speaking the
keeper's wire format (one JSON line in, one out): the transport boundary
the package's own view crosses, not a stand-in for any hub logic.
"""

from __future__ import annotations

import json
import os
import re
import socket
import tempfile
import threading
from importlib.util import find_spec

import pytest
from django.test import Client, override_settings
from django.urls import reverse

from config.settings._keeper_console import keeper_console_apps, keeper_review_relay
from tests.mfa_session import force_login_with_mfa

_KEEPER_APP_PRESENT = find_spec("scitex_security") is not None and (
    find_spec("scitex_security._django") is not None
)
needs_keeper_app = pytest.mark.skipif(
    not _KEEPER_APP_PRESENT, reason="scitex-security without _django"
)

REVIEW_PATH = "/security/keeper/review/"


# --------------------------------------------------------------- settings parse
@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, None),
        ("", None),
        ("   ", None),
        ('["ssh", "-T", "scitex-keeper-review"]', ["ssh", "-T", "scitex-keeper-review"]),
        ("ssh -T scitex-keeper-review", ["ssh", "-T", "scitex-keeper-review"]),
        ("[1, 2]", None),
        ('["ssh", ""]', None),
        ("[not json", None),
        ("ssh 'unterminated", None),
    ],
)
def test_relay_setting_parses_only_an_argv(raw, expected):
    # Arrange / Act
    result = keeper_review_relay(raw)
    # Assert
    assert result == expected


@needs_keeper_app
def test_keeper_app_is_installed():
    # Arrange
    from django.conf import settings

    # Act
    installed = "scitex_security._django" in settings.INSTALLED_APPS
    # Assert
    assert (installed, keeper_console_apps()) == (True, ["scitex_security._django"])


@needs_keeper_app
def test_review_route_is_the_hub_wrapper_under_the_package_name():
    # Arrange
    from django.urls import resolve

    # Act
    match = resolve(REVIEW_PATH)
    # Assert
    assert (match.view_name, match.func.__module__) == (
        "scitex_security_keeper:review",
        "config.keeper_review",
    )


# ------------------------------------------------------------------- access
def _user(django_user_model, name, *, staff=False, superuser=False):
    return django_user_model.objects.create_user(
        username=name,
        email=f"{name}@example.com",
        password=None,
        is_staff=staff,
        is_superuser=superuser,
    )


@needs_keeper_app
@pytest.mark.django_db
def test_anonymous_visitor_is_sent_to_sign_in():
    # Arrange
    client = Client()
    # Act
    response = client.get(REVIEW_PATH)
    # Assert
    assert response.status_code == 302


@needs_keeper_app
@pytest.mark.django_db
@pytest.mark.parametrize("staff", [False, True], ids=["ordinary", "staff"])
@override_settings(SCITEX_SECURITY_KEEPER_REVIEW_RELAY=None)
def test_non_superuser_is_refused(client, django_user_model, staff):
    # Arrange
    user = _user(django_user_model, f"nonsu-{staff}", staff=staff)
    force_login_with_mfa(client, user)
    # Act
    response = client.get(REVIEW_PATH)
    # Assert
    assert (response.status_code, b"Keeper not connected" in response.content) == (
        403,
        False,
    )


@needs_keeper_app
@pytest.mark.django_db
@override_settings(
    SCITEX_SECURITY_KEEPER_REVIEW_RELAY=None, SCITEX_SECURITY_KEEPER_REVIEW_SOCKET=None
)
def test_superuser_sees_keeper_not_connected_when_unconfigured(client, django_user_model):
    # Arrange
    admin = _user(django_user_model, "su-unset", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    response = client.get(REVIEW_PATH)
    # Assert
    assert (response.status_code, b"Keeper not connected" in response.content) == (
        503,
        True,
    )


class _KeeperSocket:
    """A Unix socket answering one review request the way the keeper does."""

    def __init__(self, answer: dict):
        self.dir = tempfile.mkdtemp(prefix="kr-")
        self.path = os.path.join(self.dir, "keeper.sock")
        self.answer = answer
        self.received: list[dict] = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(1)
        self.thread = threading.Thread(target=self._serve_one, daemon=True)
        self.thread.start()

    def _serve_one(self):
        conn, _ = self.server.accept()
        with conn:
            line = conn.makefile("rb").readline()
            self.received.append(json.loads(line))
            conn.sendall(json.dumps(self.answer).encode() + b"\n")

    def close(self):
        self.server.close()
        self.thread.join(timeout=5)
        if os.path.exists(self.path):
            os.unlink(self.path)
        os.rmdir(self.dir)


@pytest.fixture
def keeper_socket():
    keeper = _KeeperSocket({"ok": True, "grants": []})
    yield keeper
    keeper.close()


@needs_keeper_app
@pytest.mark.django_db
def test_superuser_sees_the_keeper_queue(client, django_user_model, keeper_socket):
    # Arrange
    admin = _user(django_user_model, "su-queue", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    # Act
    with override_settings(
        SCITEX_SECURITY_KEEPER_REVIEW_RELAY=None,
        SCITEX_SECURITY_KEEPER_REVIEW_SOCKET=keeper_socket.path,
    ):
        response = client.get(REVIEW_PATH)
    keeper_socket.thread.join(timeout=5)
    # Assert
    assert (
        response.status_code,
        b"No requests are waiting for approval." in response.content,
        [(r.get("op"), r.get("agent")) for r in keeper_socket.received],
    ) == (200, True, [("review.pending", f"operator-{admin.pk}")])


# --------------------------------------------------------------------- menu
@needs_keeper_app
@pytest.mark.django_db
@pytest.mark.parametrize(
    "superuser, shown", [(False, False), (True, True)], ids=["staff", "superuser"]
)
def test_menu_link_is_for_superusers_only(client, django_user_model, superuser, shown):
    # Arrange
    user = _user(django_user_model, f"menu-{superuser}", staff=True, superuser=superuser)
    force_login_with_mfa(client, user)
    link = f'href="{reverse("scitex_security_keeper:review")}"'.encode()
    # Act
    response = client.get("/keyboard-shortcuts/")
    # Assert
    assert (response.status_code, link in response.content) == (200, shown)


if __name__ == "__main__":
    pytest.main([os.path.abspath(__file__)])


@needs_keeper_app
@pytest.mark.django_db
def test_another_account_is_told_which_one_it_is(client, django_user_model):
    # Arrange
    client.force_login(_user(django_user_model, "everyday"))
    # Act
    response = client.get(REVIEW_PATH, headers={"Accept-Language": "en"})
    # Assert
    assert "You are signed in as everyday." in response.content.decode()


@needs_keeper_app
@pytest.mark.django_db
def test_changing_the_account_leads_back_to_the_review_page(client, django_user_model):
    # Arrange
    client.force_login(_user(django_user_model, "everyday"))
    page = client.get(REVIEW_PATH).content.decode()
    after = re.search(r'name="next" value="([^"]+signin[^"]*)"', page)[1]
    # Act
    response = client.post(reverse("account_logout"), {"next": after})
    # Assert
    assert (response["Location"], "_auth_user_id" in client.session) == (
        f"{reverse('auth_app:signin')}?next=%2Fsecurity%2Fkeeper%2Freview%2F",
        False,
    )


@needs_keeper_app
@pytest.mark.django_db
def test_a_waiting_request_names_the_account_and_the_entry_for_the_code(
    client, django_user_model
):
    # Arrange
    admin = _user(django_user_model, "su-look", staff=True, superuser=True)
    force_login_with_mfa(client, admin)
    keeper = _KeeperSocket({"ok": True, "grants": [WAITING]})
    # Act
    with override_settings(
        SCITEX_SECURITY_KEEPER_REVIEW_RELAY=None,
        SCITEX_SECURITY_KEEPER_REVIEW_SOCKET=keeper.path,
    ):
        page = client.get(REVIEW_PATH, headers={"Accept-Language": "en"}).content.decode()
    keeper.close()
    # Assert
    assert [
        words in page
        for words in (
            "signed in as su-look",
            "for example “SciTeX: keeper@…”",
            'value="g-20261223000000-abcdef01"',
            "about 45 min",
        )
    ] == [True] * 4


#: One request as the keeper lists it.
WAITING = {
    "id": "g-20261223000000-abcdef01",
    "name": "example-key.gpg",
    "agent": "cc-example",
    "host": "host-1",
    "reason": "a try",
    "use": "",
    "ttl": "5m",
    "seconds_left": 2700,
}


# EOF
