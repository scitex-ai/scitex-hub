#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The signup password rules hold on the server, not only in the page.

UX audit 2026-12-04 (m1): the signup page's submit handler threw on its first
line, so its password checks never ran and the browser posted any password.
The form accepted it -- "short" produced a pending signup and the
verify-email page. The listed rules are now enforced by SignupForm.
"""

import pytest

from apps.infra.auth_app.forms import SignupForm

VALID = {
    "username": "rule-probe",
    "email": "rule-probe@example.com",
    "agree_terms": True,
}


def _password_errors(password: str) -> list[str]:
    form = SignupForm(data={**VALID, "password": password})
    form.is_valid()
    return form.errors.get("password", [])


@pytest.mark.parametrize(
    "password",
    ["short", "alllowercase1!", "ALLUPPERCASE1!", "NoDigitsHere!", "NoSpecial123"],
)
def test_signup_form_rejects_password_missing_a_listed_rule(password):
    # Arrange
    candidate = password
    # Act
    errors = _password_errors(candidate)
    # Assert
    assert errors, f"{candidate!r} was accepted"


def test_signup_form_accepts_password_meeting_every_rule():
    # Arrange
    candidate = "Str0ng-Passw0rd!"
    # Act
    errors = _password_errors(candidate)
    # Assert
    assert errors == []


def test_rejection_names_the_missing_rules():
    # Arrange
    candidate = "short"
    # Act
    message = " ".join(_password_errors(candidate))
    # Assert
    assert "at least 8 characters" in message and "uppercase" in message
