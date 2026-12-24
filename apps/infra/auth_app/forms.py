#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import re

from django import forms
from django.utils.translation import gettext_lazy as _


def _reachable_address(typed: str) -> str:
    """The normalised address, or an error when no code could ever reach it."""
    from .mail_domain import problem_with

    email = typed.strip().lower()
    problem = problem_with(email)
    if problem:
        raise forms.ValidationError(problem)
    return email


class SignupAddressForm(forms.Form):
    """The corrected address of a sign-up that waits for its code."""

    email = forms.EmailField()

    def clean_email(self):
        return _reachable_address(self.cleaned_data["email"])


class SignupForm(forms.Form):
    """Form for user registration."""

    username = forms.CharField(
        max_length=39,  # GitHub's maximum username length
        min_length=1,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "autocomplete": "username",
                "placeholder": _("Choose a username (e.g., john-doe-42)"),
            }
        ),
        help_text="Username may only contain alphanumeric characters, hyphens, and underscores. Cannot begin or end with a hyphen.",
    )
    email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "autocomplete": "email",
                "placeholder": "your.email@example.com",
            }
        )
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "autocomplete": "new-password",
                "placeholder": _("Create a strong password"),
            }
        )
    )
    agree_terms = forms.BooleanField(
        required=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        label="I agree to the Terms of Service and Privacy Policy",
    )

    def clean_username(self):
        """Validate username follows GitHub-style rules and is unique."""
        username = self.cleaned_data["username"]

        # GitHub-style validation rules
        if not re.match(r"^[a-zA-Z0-9]([a-zA-Z0-9-_]*[a-zA-Z0-9])?$", username):
            raise forms.ValidationError(
                "Username may only contain alphanumeric characters, hyphens, and underscores. "
                "Username cannot begin or end with a hyphen or underscore, and cannot contain consecutive hyphens."
            )

        # Check for consecutive hyphens (GitHub doesn't allow this)
        if "--" in username:
            raise forms.ValidationError("Username cannot contain consecutive hyphens.")

        # Reserved usernames (like GitHub)
        reserved_usernames = [
            "admin",
            "administrator",
            "api",
            "auth",
            "billing",
            "blog",
            "cloud",
            "code",
            "core",
            "dashboard",
            "dev",
            "docs",
            "help",
            "login",
            "logout",
            "project",
            "projects",
            "scholar",
            "signup",
            "static",
            "support",
            "terms",
            "privacy",
            "about",
            "contact",
            "settings",
            "user",
            "users",
            "viz",
            "writer",
            "root",
            "system",
            "scitex",
        ]
        # And every first path segment of the site: a user of that name would
        # have no reachable profile.
        from .validators import get_reserved_usernames

        if username.lower() in {*reserved_usernames, *get_reserved_usernames()}:
            raise forms.ValidationError("This username is reserved.")

        # NO UNIQUENESS CHECK HERE, deliberately (hub auth lifecycle P0).
        #
        # This validator used to raise "This username is already taken." for any
        # existing row, which made signup()'s inactive-account resume/expiry
        # branch UNREACHABLE: form.is_valid() was already False, so a pending
        # signup could never be resumed and its owner was told to "wait 1 hour
        # for the account to expire" — advice that led nowhere, because the
        # expiry branch it referred to could not run either.
        #
        # Existence is a LIFECYCLE question with four answers (create / resend /
        # resume / refuse) and a field validator can only say "no". It is
        # decided in the view via auth_app.pending_signup.classify_pending_signup,
        # so the response can be both actionable and non-enumerating.
        return username

    def clean_email(self):
        """Normalise the address. Existence is NOT decided here.

        Same reason as ``clean_username``: a uniqueness error here would mask
        the pending/resume path. See auth_app.pending_signup for the lifecycle
        and for why the answer must not reveal whether an address is known.
        """
        return _reachable_address(self.cleaned_data["email"])

    def clean_password(self):
        """Enforce the password rules the signup page lists, on the SERVER.

        These were checked only in the page's submit handler, and that handler
        threw before reaching them (UX audit 2026-12-04, m1), so any password,
        "short" included, was accepted. A browser check is a convenience; the
        rule has to hold here.
        """
        password = self.cleaned_data["password"]
        missing = [
            label
            for label, ok in (
                (_("at least 8 characters"), len(password) >= 8),
                (_("at least one lowercase letter"), re.search(r"[a-z]", password)),
                (_("at least one uppercase letter"), re.search(r"[A-Z]", password)),
                (_("at least one number"), re.search(r"\d", password)),
                (
                    _("at least one special character"),
                    re.search(r"[^A-Za-z0-9]", password),
                ),
            )
            if not ok
        ]
        if missing:
            raise forms.ValidationError(
                _("Password must contain %(rules)s.")
                % {"rules": ", ".join(str(m) for m in missing)}
            )
        return password


class LoginForm(forms.Form):
    """Form for user login."""

    username = forms.CharField(
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "Username or Email"}
        ),
        label="Username or Email",
    )
    password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "Password"}
        )
    )
    remember_me = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
        label="Remember me",
    )


# EOF
