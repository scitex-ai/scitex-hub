#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""All six email-verification code boxes fit on a phone.

UX audit 2026-12-04 (M13): at 390x844 the verify-email card showed only four
of the six code boxes; the row was a fixed 6 x 50 px + 5 x 10 px gaps, wider
than the card body, so the last two were clipped and a phone user saw a
four-box form for a six-digit code. The boxes now shrink to fit.

The check is geometric, not a screenshot: every box must lie inside both the
viewport and its card, at the narrowest phone width we support (320 px) and
at the audited one (390 px). It also pins the accessibility contract the
same audit asked for (m4): each box is labelled "Digit n of 6" and the first
offers the OS one-time-code autofill.
"""

import pytest

from tests.e2e.playwright.conftest import IPHONE_14

VERIFY_URL = "/auth/verify-email/?email=otp-layout%40example.com"
SUBPIXEL = 0.5
MIN_TAP_WIDTH = 28

GEOMETRY_JS = """() => {
    const boxes = [...document.querySelectorAll('.otp-digit')];
    const card = boxes.length ? boxes[0].closest('.card') : null;
    const r = (el) => { const b = el.getBoundingClientRect();
        return {left: b.left, right: b.right, width: b.width}; };
    return {
        viewport: document.documentElement.clientWidth,
        card: card ? r(card) : {left: 0, right: 0, width: 0},
        boxes: boxes.map(r),
    };
}"""


@pytest.fixture(params=[320, 360, 390], ids=lambda w: f"{w}px")
def phone_page(request, browser, pw_base_url):
    context = browser.new_context(
        base_url=pw_base_url,
        viewport={"width": request.param, "height": 844},
        user_agent=IPHONE_14["user_agent"],
        device_scale_factor=IPHONE_14["device_scale_factor"],
        is_mobile=True,
        has_touch=True,
        ignore_https_errors=True,
    )
    page = context.new_page()
    response = page.goto(VERIFY_URL)
    assert response is not None and response.status == 200
    page.wait_for_load_state("load")
    yield page
    context.close()


@pytest.fixture
def geometry(phone_page):
    return phone_page.evaluate(GEOMETRY_JS)


def test_verify_page_renders_six_code_boxes(geometry):
    # Arrange
    boxes = geometry["boxes"]
    # Act
    count = len(boxes)
    # Assert
    assert count == 6, f"expected 6 code boxes, found {count}"


def test_no_code_box_is_clipped_by_the_viewport(geometry):
    # Arrange
    width = geometry["viewport"]
    # Act
    clipped = [
        (i, box)
        for i, box in enumerate(geometry["boxes"], start=1)
        if box["left"] < -SUBPIXEL or box["right"] > width + SUBPIXEL
    ]
    # Assert
    assert clipped == [], f"boxes outside the {width} px viewport: {clipped}"


def test_no_code_box_is_clipped_by_the_card(geometry):
    # Arrange
    card = geometry["card"]
    # Act
    clipped = [
        (i, box)
        for i, box in enumerate(geometry["boxes"], start=1)
        if box["left"] < card["left"] - SUBPIXEL
        or box["right"] > card["right"] + SUBPIXEL
    ]
    # Assert
    assert clipped == [], f"boxes outside the card {card}: {clipped}"


def test_code_boxes_stay_wide_enough_to_tap(geometry):
    # Arrange
    boxes = geometry["boxes"]
    # Act
    narrow = [
        (i, b["width"])
        for i, b in enumerate(boxes, start=1)
        if b["width"] < MIN_TAP_WIDTH
    ]
    # Assert
    assert narrow == [], f"boxes narrower than {MIN_TAP_WIDTH} px: {narrow}"


def test_each_code_box_is_labelled_digit_n_of_6(phone_page):
    # Arrange
    digits = phone_page.locator(".otp-digit")
    # Act
    labels = [digits.nth(i).get_attribute("aria-label") for i in range(digits.count())]
    # Assert
    assert labels == [f"Digit {n} of 6" for n in range(1, 7)]


def test_first_code_box_offers_one_time_code_autofill(phone_page):
    # Arrange
    first = phone_page.locator(".otp-digit").nth(0)
    # Act
    autocomplete = first.get_attribute("autocomplete")
    # Assert
    assert autocomplete == "one-time-code"


def test_os_autofill_of_whole_code_spreads_across_boxes(phone_page):
    """iOS/Android put the whole code into the first box; it must fan out."""
    # Arrange: block the auto-submit call; only the fan-out is under test.
    phone_page.route("**/auth/api/verify-email/", lambda route: route.abort())
    # Act
    phone_page.locator(".otp-digit").nth(0).fill("123456")
    values = phone_page.eval_on_selector_all(
        ".otp-digit", "els => els.map(e => e.value)"
    )
    # Assert
    assert values == list("123456")
