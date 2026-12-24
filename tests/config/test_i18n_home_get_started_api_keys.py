#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_i18n_home_get_started_api_keys.py
"""Japanese mode: Home, a new project's get-started page and API keys read in Japanese.

UX journey 2026-12-06 (snag S24): under ja the get-started page shown after
creating a project and Settings > API keys stayed English. The strings were
wrapped for translation, but the ja catalog had no entries for them, and
Django silently falls back to the English msgid.

Two kinds of check:

1. Catalog coverage: every msgid used by the files behind those pages has a
   non-empty, non-fuzzy ja msgstr. This catches a NEW string added to one of
   these files without a translation, whatever page state renders it.
2. Rendering: the pages render in ja without the English sentences the audit
   saw, with an en control proving each spot really renders.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from babel.messages.pofile import read_po
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from apps.infra.project_app.models import Project

PROJECT_ROOT = Path(__file__).resolve().parents[2]
JA_CATALOG = PROJECT_ROOT / "locale" / "ja" / "LC_MESSAGES" / "django.po"

#: The files that render Home (logged in), the get-started page and API keys.
SOURCES = [
    "apps/workspace/apps_app/templates/apps_app/launcher.html",
    "apps/workspace/apps_app/templates/apps_app/partials/first_run_checklist.html",
    "apps/workspace/apps_app/templates/apps_app/partials/launcher_tile.html",
    "apps/workspace/apps_app/templates/apps_app/partials/launcher_tile_badges.html",
    "apps/workspace/apps_app/templates/apps_app/partials/launcher_planned_tile.html",
    "apps/workspace/apps_app/templates/apps_app/partials/launcher_planned_sheet.html",
    "templates/onboarding/first_login_welcome.html",
    "templates/onboarding/project_next_steps.html",
    "apps/infra/project_app/services/next_steps.py",
    "apps/infra/project_app/views/projects/get_started.py",
    "apps/infra/accounts_app/templates/accounts_app/api_keys.html",
    "apps/infra/accounts_app/services/api_key_scope_choices.py",
    "apps/infra/accounts_app/templates/accounts_app/partials/settings_nav.html",
    "apps/infra/auth_app/views/account.py",
]

_TRANS = re.compile(
    r"""\{%\s*trans\s+(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')"""
    r"""(?:\s+context\s+["']([^"']*)["'])?"""
)
_BLOCK = re.compile(
    r"\{%\s*blocktrans(?:late)?\b([^%]*)%\}(.*?)\{%\s*endblocktrans(?:late)?\s*%\}",
    re.S,
)
_BLOCK_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_BLOCK_CTX = re.compile(r"""context\s+["']([^"']*)["']""")
_GETTEXT = {"_", "gettext", "gettext_lazy"}
_PGETTEXT = {"pgettext", "pgettext_lazy"}


def _template_msgids(text):
    for match in _TRANS.finditer(text):
        msgid = match.group(1) if match.group(1) is not None else match.group(2)
        yield match.group(3), msgid
    for match in _BLOCK.finditer(text):
        options, body = match.group(1), _BLOCK_VAR.sub(r"%(\1)s", match.group(2))
        if "trimmed" in options:
            body = " ".join(line.strip() for line in body.strip().splitlines())
        context = _BLOCK_CTX.search(options)
        yield (context.group(1) if context else None), body


def _python_msgids(text):
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", ""))
        args = [a.value for a in node.args if isinstance(a, ast.Constant)]
        if name in _GETTEXT and args and isinstance(args[0], str):
            yield None, args[0]
        elif name in _PGETTEXT and len(args) >= 2:
            yield args[0], args[1]


def _msgids(relative_path):
    text = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
    if relative_path.endswith(".py"):
        return list(_python_msgids(text))
    return list(_template_msgids(text))


@pytest.fixture(scope="module")
def ja_catalog():
    with JA_CATALOG.open(encoding="utf-8") as handle:
        return read_po(handle, locale="ja")


@pytest.mark.parametrize("relative_path", SOURCES)
def test_every_msgid_in_source_has_a_japanese_translation(ja_catalog, relative_path):
    # Arrange
    msgids = _msgids(relative_path)
    # Act
    missing = [
        (context, msgid)
        for context, msgid in msgids
        if not (entry := ja_catalog.get(msgid, context=context))
        or not entry.string
        or entry.fuzzy
    ]
    # Assert
    assert missing == [], f"untranslated in {relative_path}: {missing}"


def test_the_extractor_finds_the_strings_the_audit_saw():
    # Arrange
    expected = {
        (None, "Active project"),
        (None, "%(name)s is ready"),
        (None, "Open manuscript"),
        (None, "Getting Started: your first API call"),
    }
    # Act
    found = {pair for path in SOURCES for pair in _msgids(path)}
    # Assert
    assert expected <= found


@pytest.mark.django_db
def test_every_catalogue_resource_noun_has_a_japanese_translation(ja_catalog):
    """The API keys page labels each scope with its catalogue resource noun
    (msgctxt "API resource"); a newly admitted resource needs a ja entry."""
    # Arrange
    from apps.infra.accounts_app.services.api_key_scope_choices import _PLAIN
    from apps.infra.public_app.services import api_catalog

    nouns = {
        _PLAIN.get(resource := entry["auth"]["scope"].split(":")[1])
        or resource.replace("-", " ")
        for section in api_catalog.packages()
        for entry in section["operations"]
        if not entry["auth"]["public"]
    }
    # Act
    missing = sorted(
        noun
        for noun in nouns
        if not (entry := ja_catalog.get(noun, context="API resource"))
        or not entry.string
    )
    # Assert
    assert missing == []


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
NAME = "ja-study"

#: English the audit saw under ja, per page.
ENGLISH_GET_STARTED = [
    "Project created",
    f"{NAME} is ready",
    "Pick where to start",
    "Open manuscript",
    "Browse files",
]
ENGLISH_API_KEYS = [
    "API keys for programmatic access",
    "Getting Started: your first API call",
    "Create a key, check it with one curl",
    "Create and edit projects",
]


@pytest.fixture
def created(settings, tmp_path, compiled_catalogs):
    """A signed-in client with a project created through /new/."""
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""
    user = User.objects.create_user("ja-user", password=PASSWORD)
    client = Client()
    client.force_login(user)
    response = client.post(
        "/new/",
        {
            "name": NAME,
            "description": "",
            "init_type": "empty",
            "project_type": "local",
            "visibility": "private",
        },
    )
    project = Project.objects.get(owner=user, name=NAME)
    return client, user, project, response


def _get(client, path, language):
    client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
    return client.get(path).content.decode()


def _present(html, phrases):
    return [phrase for phrase in phrases if phrase in html]


@pytest.mark.django_db
def test_launcher_project_picker_is_japanese(created):
    # Arrange
    client, _user, _project, _response = created
    # Act
    ja, en = _get(client, "/apps/", "ja"), _get(client, "/apps/", "en")
    # Assert
    assert (
        'class="launcher-active-project-label">アクティブなプロジェクト<' in ja,
        'class="launcher-active-project-label">Active project<' in en,
    ) == (True, True)


@pytest.mark.django_db
def test_get_started_page_is_japanese(created):
    # Arrange
    client, _user, _project, response = created
    path = response["Location"]
    # Act
    ja, en = _get(client, path, "ja"), _get(client, path, "en")
    # Assert
    assert (
        _present(ja, ENGLISH_GET_STARTED),
        _present(en, ENGLISH_GET_STARTED),
        f"{NAME} の準備ができました" in ja,
    ) == ([], ENGLISH_GET_STARTED, True)


@pytest.mark.django_db
def test_api_keys_page_is_japanese(created):
    # Arrange
    client, _user, _project, _response = created
    path = reverse("accounts_app:api_keys")
    # Act
    ja, en = _get(client, path, "ja"), _get(client, path, "en")
    # Assert
    assert (_present(ja, ENGLISH_API_KEYS), _present(en, ENGLISH_API_KEYS)) == (
        [],
        ENGLISH_API_KEYS,
    )
