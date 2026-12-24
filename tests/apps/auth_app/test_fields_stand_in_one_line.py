"""Fields and full-width buttons of the account pages share their left and right edge."""

import pytest

from tests.apps.onboarding_browser import add_shared_styles, local_signup_page

PAGES = {
    "sign up": "/auth/signup/",
    "sign in": "/auth/signin/",
    "password": "/auth/forgot-password/",
    "code": "/auth/verify-email/?email=somebody@univ.ac.jp",
}

#: Left and right edge of everything that fills the width of its form: a field
#: on its own, a field with its buttons, a button.
EDGES = """() => {
  document.querySelectorAll("details").forEach((d) => (d.open = true));
  const parts = [...document.querySelectorAll(
    ".fields-in-line .input-group, .fields-in-line .form-control, " +
    ".fields-in-line .btn.w-100, .fields-in-line .btn-primary"
  )].filter((e) =>
    e.offsetWidth && !e.classList.contains("otp-digit") &&
    !(e.parentElement.closest(".input-group"))
  );
  return parts.map((e) => {
    const box = e.getBoundingClientRect();
    return [Math.round(box.left), Math.round(box.right)].join("-");
  });
}"""


@pytest.mark.parametrize("width", [1280, 390])
@pytest.mark.parametrize("page_name", PAGES)
def test_the_parts_of_the_form_have_the_same_edges(live_server, page_name, width):
    # Arrange
    viewport = {"width": width, "height": 900}
    # Act
    with local_signup_page(live_server, viewport=viewport) as page:
        page.goto(live_server.url + PAGES[page_name])
        add_shared_styles(page, live_server)
        page.wait_for_timeout(500)
        edges = page.evaluate(EDGES)
    # Assert
    assert (len(edges) >= 2, len(set(edges))) == (True, 1), edges
