"""Input arriving after parsing but before deferred scripts complete."""

from django.urls import reverse

from tests.apps.onboarding_browser import local_signup_page


def test_early_otp_input_advances_before_dom_content_loaded(live_server):
    # Arrange
    with local_signup_page(live_server) as page:
        page.add_init_script("""
            document.addEventListener("readystatechange", () => {
                if (document.readyState !== "interactive") return;
                const first = document.querySelector(".otp-digit");
                first.value = "1";
                first.dispatchEvent(new Event("input", { bubbles: true }));
            });
        """)

        # Act
        page.goto(
            live_server.url
            + reverse("auth_app:verify_email")
            + "?email=test@example.com"
        )

        # Assert
        assert (
            page.locator(".otp-digit")
            .nth(1)
            .evaluate("el => el === document.activeElement")
        )
