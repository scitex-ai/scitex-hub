"""No page fails silently: a script that cannot load shows the top banner.

Operator 2026-12-06: the password page on an iPhone "simply did nothing".
These run against the live test server with the built assets, on the
desktop and the 390x844 phone fixtures.
"""

import pytest

from tests.e2e.playwright.page_ready import wait_for_page_ready

BANNER = "#stx-load-error-banner"
#: One page script the landing page needs; aborting it is a real load failure.
BLOCKED = "**/static/vite/**/theme-switcher*.js"


def _banner_after_blocking(page):
    page.route(BLOCKED, lambda route: route.abort())
    page.goto("/", wait_until="load")
    page.locator(BANNER).wait_for(state="visible", timeout=10_000)
    return page.locator(BANNER)


@pytest.mark.parametrize("fixture", ["desktop_page", "mobile_page"])
def test_a_blocked_page_script_shows_the_banner(request, fixture, screenshot):
    # Arrange
    page = request.getfixturevalue(fixture)
    # Act
    banner = _banner_after_blocking(page)
    box = banner.bounding_box()
    width = page.viewport_size["width"]
    title = page.locator("h1").first.bounding_box()
    screenshot(page, f"load_error_banner_{fixture}")
    # Assert -- shown once, at the top, inside the screen, with a Reload
    # action, and above the page title instead of covering it.
    assert (
        page.locator(BANNER).count(),
        box["y"] < page.viewport_size["height"] / 3,
        box["x"] >= 0 and box["x"] + box["width"] <= width,
        banner.get_by_role("button", name="Reload").is_visible(),
        banner.get_attribute("role"),
        title is None or title["y"] >= box["y"] + box["height"],
    ) == (1, True, True, True, "alert", True)


@pytest.mark.parametrize("fixture", ["desktop_page", "mobile_page"])
def test_a_healthy_page_shows_no_banner(request, fixture):
    # Arrange
    page = request.getfixturevalue(fixture)
    # Act
    page.goto("/", wait_until="load")
    wait_for_page_ready(page)
    page.wait_for_timeout(1_000)
    # Assert
    assert page.locator(BANNER).count() == 0
