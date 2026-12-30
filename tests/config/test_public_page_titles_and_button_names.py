#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Public pages name themselves, and their buttons have accessible names.

UX audit 2026-12-04:

m3  Landing, signup, login, verify-email and pricing all had the tab title
    "SciTeX® (dev)", so tabs, history and screen readers could not tell them
    apart.
m4  Icon-only buttons had no accessible name (Lighthouse ``button-name``): the
    password-visibility toggle on login and signup (and the three on the
    account settings page).

Rendered through the real URL routing and templates, not the tag in isolation.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

PUBLIC_PAGES = {
    "/": None,
    "/auth/signup/": "Sign up",
    "/auth/login/": "Sign in",
    "/auth/verify-email/": "Verify email",
    "/pricing/": "Pricing",
}
_TITLE = re.compile(r"<title>(.*?)</title>", re.S)


class _ButtonNames(HTMLParser):
    """Collect each <button>'s accessible name (aria-label/labelledby/title/text)."""

    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[tuple[str, str]] = []
        self._stack: list[list[str]] = []

    def handle_starttag(self, tag, attrs):
        if tag != "button":
            return
        a = dict(attrs)
        explicit = (
            a.get("aria-label") or a.get("aria-labelledby") or a.get("title") or ""
        )
        ident = a.get("id") or a.get("class") or "?"
        self._stack.append([ident, explicit.strip()])

    def handle_data(self, data):
        for entry in self._stack:
            entry.append(data)

    def handle_endtag(self, tag):
        if tag == "button" and self._stack:
            ident, explicit, *text = self._stack.pop()
            self.buttons.append((ident, explicit or "".join(text).strip()))


def _unnamed_buttons(html: str) -> list[str]:
    parser = _ButtonNames()
    parser.feed(html)
    return [ident for ident, name in parser.buttons if not name]


def _title(html: str) -> str:
    match = _TITLE.search(html)
    return " ".join(match.group(1).split()) if match else ""


@pytest.fixture
def public_html(db) -> dict[str, str]:
    client = Client()
    pages = {}
    for path in PUBLIC_PAGES:
        response = client.get(path, follow=True)
        assert response.status_code == 200, path
        pages[path] = response.content.decode()
    return pages


def test_public_pages_have_distinct_titles(public_html):
    # Arrange
    titles = {path: _title(html) for path, html in public_html.items()}
    # Act
    duplicates = {t for t in titles.values() if list(titles.values()).count(t) > 1}
    # Assert
    assert not duplicates, f"pages share a tab title: {titles}"


@pytest.mark.parametrize(
    "path,label", [(p, label) for p, label in PUBLIC_PAGES.items() if label]
)
def test_public_page_title_names_the_page(public_html, path, label):
    # Arrange
    html = public_html[path]
    # Act
    title = _title(html)
    # Assert
    assert title.startswith(label), f"{path}: title {title!r} does not name the page"


@pytest.mark.parametrize("path", ["/auth/signup/", "/auth/login/"])
def test_every_button_on_auth_page_has_an_accessible_name(public_html, path):
    # Arrange
    html = public_html[path]
    # Act
    unnamed = _unnamed_buttons(html)
    # Assert
    assert unnamed == [], f"{path}: buttons without an accessible name: {unnamed}"


def test_account_settings_password_toggles_have_accessible_names(db):
    # Arrange
    user = get_user_model().objects.create_user(
        username="a11y-probe", email="a11y-probe@example.com", password="Pw-123456!"
    )
    client = Client()
    client.force_login(user)
    html = client.get("/accounts/settings/profile/", follow=True).content.decode()
    # Act
    unnamed = [b for b in _unnamed_buttons(html) if "toggle-password" in b]
    # Assert
    assert "toggle-password" in html and unnamed == [], f"unnamed toggles: {unnamed}"
