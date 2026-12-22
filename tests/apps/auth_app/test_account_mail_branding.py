from types import SimpleNamespace

import pytest

from apps.infra.auth_app.adapters import SciTexAccountAdapter


@pytest.mark.django_db
def test_confirmation_email_uses_hub_domain_and_preserves_confirmation_path(
    settings, django_user_model
):
    settings.SITE_URL = "https://dev.example.org"
    settings.ACCOUNT_EMAIL_SUBJECT_PREFIX = "[example.com] "
    ctx = {
        "current_site": SimpleNamespace(name="example.com", domain="example.com"),
        "activate_url": "http://dev.example.org/auth/social/confirm-email/sample/?next=/",
        "user": django_user_model(username="demo"),
    }
    message = SciTexAccountAdapter().render_mail(
        "account/email/email_confirmation", "test@example.org", ctx
    )
    assert message.subject.startswith("[SciTeX Hub]")
    assert "example.com" not in message.body
    assert (
        "https://dev.example.org/auth/social/confirm-email/sample/?next=/"
        in message.body
    )
    assert ctx["activate_url"].startswith("http://")
