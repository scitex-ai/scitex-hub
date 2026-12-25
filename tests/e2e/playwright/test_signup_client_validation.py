#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The signup form's client-side password check actually runs.

UX audit 2026-12-04 (m1) recorded a page error "Cannot read properties of
null (reading 'style')" during signup. The submit handler began by hiding a
``.form-message.success`` element the page does not have, so it threw on
every submit: the password checks after it never ran and the browser fell
through to a native POST. A weak password must instead be stopped in the
page, with the inline error shown and no script error.
"""

import pytest

SIGNUP_URL = "/auth/signup/"


@pytest.fixture
def weak_password_submit(desktop_page):
    errors = []
    desktop_page.on("pageerror", lambda exc: errors.append(str(exc)))
    response = desktop_page.goto(SIGNUP_URL)
    assert response is not None and response.status == 200
    desktop_page.wait_for_load_state("load")
    desktop_page.fill("#id_username", "weak-password-probe")
    desktop_page.fill("#id_email", "weak-password-probe@example.com")
    desktop_page.fill("#id_password", "short")
    desktop_page.check("#id_agree_terms")
    desktop_page.click("#signup-form button[type=submit]")
    desktop_page.wait_for_timeout(500)
    return desktop_page, errors


def test_signup_submit_raises_no_page_error(weak_password_submit):
    # Arrange
    _page, errors = weak_password_submit
    # Act
    style_errors = [e for e in errors if "style" in e]
    # Assert
    assert style_errors == [], f"signup submit threw: {style_errors}"


def test_weak_password_is_stopped_in_the_page(weak_password_submit):
    # Arrange
    page, _errors = weak_password_submit
    # Act
    banner = page.locator("#js-error-message")
    # Assert
    assert banner.is_visible(), "client-side password error banner not shown"
