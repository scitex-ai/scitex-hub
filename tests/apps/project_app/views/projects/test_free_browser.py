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


@pytest.mark.parametrize(("width", "height"), [(320, 640), (390, 850)])
@pytest.mark.django_db(transaction=True)
def test_project_actions_clear_open_agent_sheet(
    live_server, client, django_user_model, settings, width, height
):
    """A fresh account can review visibility and reach Create without closing chat."""
    from allauth.account.models import EmailAddress

    from apps.infra.accounts_app.models import UserProfile

    # Avoid provisioning a real account or repository.
    (user,) = django_user_model.objects.bulk_create(
        [django_user_model(username="paper-reader", email="paper@example.invalid")]
    )
    UserProfile.objects.get_or_create(user=user)
    EmailAddress.objects.bulk_create(
        [EmailAddress(user=user, email=user.email, primary=True, verified=True)]
    )
    client.force_login(user)
    with local_signup_page(
        live_server, viewport={"width": width, "height": height}, has_touch=True
    ) as page:
        page.context.add_cookies(
            [
                {
                    "name": settings.SESSION_COOKIE_NAME,
                    "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                    "url": live_server.url,
                }
            ]
        )
        page.route(
            live_server.url + "/api/project/check-name/**",
            lambda route: route.fulfill(
                json={"available": True, "message": "Available"}
            ),
        )
        page.context.new_cdp_session(page).send(
            "Emulation.setSafeAreaInsetsOverride", {"insets": {"bottom": 34}}
        )
        page.goto(live_server.url + "/new/", wait_until="domcontentloaded")
        page.locator("html.stx-agent-sheet:not(.stx-agent-sheet-tall)").wait_for()
        name = page.get_by_role("textbox", name="Project name")
        assert (
            name.get_attribute("aria-describedby")
            == "project-name-help availability-message"
        )
        for invalid, guidance in [
            (" first-paper", "Remove spaces"),
            ("first-paper.", "sleep-study"),
        ]:
            name.fill(invalid)
            assert name.evaluate("e => e.validity.patternMismatch")
            assert name.get_attribute("aria-invalid") == "true"
            assert page.locator("#create-submit-btn").is_disabled()
            assert guidance in page.locator("#availability-message").inner_text()
        name.fill("first-paper")
        assert name.get_attribute("aria-invalid") is None
        page.locator("#name-availability").get_by_text("Available").wait_for(
            timeout=5000
        )
        assert page.get_by_role("status").filter(has_text="Available").is_visible()
        page.keyboard.press("Tab")
        description = page.locator("#description")
        assert description.evaluate("e => e === document.activeElement")
        assert description.evaluate(
            """e => {
                const rect = e.getBoundingClientRect();
                return document.elementFromPoint(rect.x + rect.width / 2, rect.bottom - 4) === e;
            }"""
        )
        private = page.locator('input[name="visibility"][value="private"]')
        assert private.is_checked()
        for value in ("public", "private"):
            option = page.locator(f'input[name="visibility"][value="{value}"]')
            option.locator("..").tap()
            assert option.is_checked()
        submit = page.locator("#create-submit-btn")
        submit.evaluate("e => e.scrollIntoView({block:'end', behavior:'instant'})")
        submit.tap(trial=True, timeout=3000)
        assert page.locator("#name").input_value() == "first-paper"
        assert page.locator("[data-dock-chat-panel]").is_visible()
