#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The agent panel's fixed 「ここでできること」 tab.

Operator 2026-12-22 (uid 3484): 「ここで何ができるか、のタブがないですね」.
Since one conversation per page, the panel opens straight into the page's
conversation, so the welcome screen's "What can I do here?" list never
showed. The tab row now carries a fixed tab with the same list, for the page
the panel floats over (``ctx_path``), not for /chat/.
"""

from __future__ import annotations

import html
import re
import subprocess
import sys
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import Client, RequestFactory

from apps.infra.llm_app.models import ChatSession
from apps.infra.llm_app.templatetags.page_capabilities import capability_context

EMPTY = "Nothing on this page can be asked of the AI yet."
SCHOLAR = "/apps/scholar/"
PROJECT_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def compiled_catalogs():
    """``*.mo`` is gitignored: compile the real .po (as tests/config/test_i18n_*)."""
    from django.utils import translation

    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield
    translation.trans_real._translations.clear()


def _signed_in_with_a_conversation(username: str) -> tuple[Client, User]:
    from apps.infra.auth_app.models import EmailVerification

    user = User.objects.create_user(
        username=username, email=f"{username}@example.com", password="unused"
    )
    EmailVerification.objects.create(user=user, email=user.email, is_verified=True)
    ChatSession.objects.create(user=user, title="seri-handwritten-1221")
    client = Client()
    client.force_login(user)
    return client, user


def _panel(page: str) -> str:
    """The tab panel's HTML (``data-capabilities-panel`` up to its close)."""
    match = re.search(
        r'<div id="stx-shell-ai-capabilities".*?</section>\s*</div>', page, re.S
    )
    assert match, "the capabilities tab panel is missing"
    return match.group(0)


def _expected(user, ctx_path: str) -> dict:
    request = RequestFactory().get("/chat/", {"embed": "1", "ctx_path": ctx_path})
    request.user = user
    return capability_context(request)


@pytest.mark.django_db
def test_the_seri_panel_has_the_fixed_tab_and_the_pages_own_list():
    # Arrange
    client, user = _signed_in_with_a_conversation("capstabseri")
    # Act
    response = client.get("/chat/", {"embed": "1", "ctx_path": "/apps/seri/"})
    page = response.content.decode()
    panel = html.unescape(_panel(page))
    expected = _expected(user, "/apps/seri/")
    titles = [
        item["title"]
        for item in expected["capability_actions"] + expected["capability_apps"]
    ]
    # Assert: the tab is there, the panel holds the host page's rows (an
    # action list, or the honest line when it has none), never invented.
    assert (
        response.status_code,
        "data-capabilities-tab" in page,
        all(title in panel for title in titles),
        (EMPTY in panel) == (not expected["capability_actions"]),
        panel.count('class="page-capabilities-item"'),
    ) == (
        200,
        True,
        True,
        True,
        len(titles),
    )


@pytest.mark.django_db
def test_the_writer_panel_lists_the_writers_registered_actions():
    # Arrange
    client, user = _signed_in_with_a_conversation("capstabwriter")
    # Act
    response = client.get("/chat/", {"embed": "1", "ctx_path": "/apps/writer/"})
    panel = html.unescape(_panel(response.content.decode()))
    actions = _expected(user, "/apps/writer/")["capability_actions"]
    # Assert: real rows of the host page (not /chat/), each asking its question.
    assert (
        len(actions) > 0,
        [a["title"] in panel for a in actions],
        [f'data-capability-prompt="{a["prompt"]}"' in panel for a in actions],
        EMPTY in panel,
    ) == (True, [True] * len(actions), [True] * len(actions), False)


@pytest.mark.django_db
def test_a_page_without_actions_says_so_in_one_line():
    # Arrange
    # Scholar registers no pane actions (its apps fallback stays as links).
    client, user = _signed_in_with_a_conversation("capstabnone")
    expected = _expected(user, SCHOLAR)
    # Act
    response = client.get("/chat/", {"embed": "1", "ctx_path": SCHOLAR})
    panel = html.unescape(_panel(response.content.decode()))
    # Assert
    assert (
        expected["capability_actions"],
        panel.count(EMPTY),
        "data-capability-prompt" in panel,
    ) == ([], 1, False)


@pytest.mark.django_db
def test_the_tab_reads_in_japanese(compiled_catalogs):
    # Arrange: the footer's language choice (Accept-Language is never used).
    client, _user = _signed_in_with_a_conversation("capstabja")
    client.cookies["django_language"] = "ja"
    # Act
    response = client.get("/chat/", {"embed": "1", "ctx_path": SCHOLAR})
    page = response.content.decode()
    # Assert
    assert (
        "ここでできること</span>" in page,
        "このページで AI に頼める操作はまだありません" in page,
    ) == (True, True)
