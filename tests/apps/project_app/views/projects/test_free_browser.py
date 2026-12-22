"""Free signup to first project, using only local services."""

import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from apps.infra.project_app.models import Project
from tests.apps.onboarding_browser import local_signup_page


def _overflow(page):
    """How many CSS pixels would require sideways scrolling?"""
    return page.evaluate(
        "Math.max(0, document.documentElement.scrollWidth - document.documentElement.clientWidth)"
    )


def _enter_code(page, code, method):
    first = page.locator(".otp-digit").first
    if method == "paste":
        page.context.grant_permissions(["clipboard-write", "clipboard-read"])
        page.evaluate("text => navigator.clipboard.writeText(text)", code)
        first.focus()
        page.keyboard.press("Control+v")
    elif method == "autofill":
        first.fill(code)
    else:
        first.press_sequentially(code)


@pytest.mark.parametrize(
    ("width", "method"), [(1280, "typing"), (390, "autofill"), (320, "paste")]
)
@pytest.mark.django_db(transaction=True)
def test_free_browser_creates_private_project(
    live_server, settings, tmp_path, mailoutbox, width, method
):
    # Arrange
    if not settings.GITEA_TOKEN or urlsplit(settings.GITEA_URL).hostname not in (
        "127.0.0.1",
        "localhost",
    ):
        pytest.skip("needs disposable loopback Gitea")
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    (tmp_path / "staticfiles").symlink_to(Path(settings.BASE_DIR) / "staticfiles")
    settings.BASE_DIR = tmp_path
    name = "free" + secrets.token_hex(5)
    email = f"{name}@example.com"
    errors = []
    widths = {}
    # Act
    with local_signup_page(
        live_server,
        viewport={"width": width, "height": 844},
        is_mobile=width < 600,
        has_touch=width < 600,
    ) as page:
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(live_server.url + "/auth/signup/")
        widths["signup"] = _overflow(page)
        page.fill("#id_username", name)
        page.fill("#id_email", email)
        page.fill("#id_password", secrets.token_urlsafe(20) + "aA1!")
        page.check("#id_agree_terms")
        page.click("#signup-form button[type=submit]")
        page.locator(".otp-digit").first.wait_for()
        widths["verify"] = _overflow(page)
        (message,) = [m for m in mailoutbox if email in m.to and "Verify" in m.subject]
        (code,) = re.findall(r"(?m)^[ \t]*(\d{6})[ \t]*$", message.body)
        _enter_code(page, code, method)
        page.wait_for_url("**/new/")
        widths["new"] = _overflow(page)
        page.fill("#name", "first-project")
        page.click("#create-submit-btn")
        page.wait_for_url("**/first-project/get-started/**", timeout=45000)
    project = Project.objects.get(owner__username=name, slug="first-project")
    try:
        # Assert
        assert (project.visibility, errors, widths) == (
            "private",
            [],
            {"signup": 0, "verify": 0, "new": 0},
        )
    finally:
        project.delete()
