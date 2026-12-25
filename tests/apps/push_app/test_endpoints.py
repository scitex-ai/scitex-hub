"""The Hub sends only to the push services that browsers use."""

from __future__ import annotations

import pytest

from apps.infra.push_app.services.endpoints import endpoint_allowed


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://web.push.apple.com/QGx",
        "https://fcm.googleapis.com/fcm/send/abc:def",
        "https://updates.push.services.mozilla.com/wpush/v2/x",
        "https://wns2-par02p.notify.windows.com/w/?token=x",
        "https://fcm.googleapis.com:443/fcm/send/abc",
    ],
)
def test_the_services_of_the_browsers_are_accepted(endpoint):
    # Arrange
    # Act
    allowed = endpoint_allowed(endpoint)
    # Assert
    assert allowed is True


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "http://fcm.googleapis.com/fcm/send/abc",
        "https://127.0.0.1/",
        "https://169.254.169.254/latest/meta-data/",
        "https://gitea:3000/",
        "https://example.com/fcm.googleapis.com",
        "https://fcm.googleapis.com.example.com/",
        "https://evilpush.apple.com.example.com/",
        "https://evil-push.apple.com/",
        "https://push.apple.com/",
        "https://fcm.googleapis.com:8443/",
        "https://fcm.googleapis.com:x/",
        "https://fcm.googleapis.com@127.0.0.1/",
        "https://user@fcm.googleapis.com/",
        "https://127.0.0.1\\@fcm.googleapis.com/",
        "https://fcm.googleapis.com/\r\nHost: x",
        "https://[fcm.googleapis.com/",
        "file:///etc/passwd",
        "https://fcm.googleapis.com/" + "x" * 3000,
    ],
)
def test_every_other_address_is_refused(endpoint):
    # Arrange
    # Act
    allowed = endpoint_allowed(endpoint)
    # Assert
    assert allowed is False
