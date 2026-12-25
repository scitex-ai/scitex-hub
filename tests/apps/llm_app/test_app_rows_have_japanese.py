#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Every app the pane lists reads in Japanese in the Japanese UI.

On a page with no declared actions, the 「ここでできること」 list shows one
row per public app (``capabilities.app_rows``): the app's manifest ``label`` as
the title and its ``ai_hint`` as the description. Those come from
``manifest.json``, which ``makemessages`` cannot read, so each app marks them in
an ``i18n_strings.py`` (the label in the "app name" context the launcher and
sidebar use) and ``locale/ja`` translates them (not fuzzy, not empty). A product
name such as FigRecipe keeps its English name, so a label counts as translated
when the compiled catalog has an entry for it, not when the text changes.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.utils import translation

PROJECT_ROOT = Path(__file__).resolve().parents[3]


APP_NAME = "app name"


def _app_texts() -> list[tuple[str, str | None, str]]:
    """(app, context, text) for every public app's label and ai_hint."""
    from apps.infra.workspace_app.capabilities import public_modules

    texts = []
    for module in public_modules():
        if module.label:
            texts.append((module.name, APP_NAME, module.label))
        if module.ai_hint:
            texts.append((module.name, None, module.ai_hint))
    return texts


def _literals(node: ast.Call) -> tuple:
    return tuple(a.value for a in node.args if isinstance(a, ast.Constant))


def _marked() -> set[tuple[str | None, str]]:
    """(context, text) of every ``*gettext_noop`` call in ``apps/**/i18n_strings.py``."""
    marked = set()
    for module in (PROJECT_ROOT / "apps").rglob("i18n_strings.py"):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name, args = getattr(node.func, "id", ""), _literals(node)
            if name == "gettext_noop" and len(args) == 1:
                marked.add((None, args[0]))
            elif name == "pgettext_noop" and len(args) == 2:
                marked.add(args)
    return marked


def _in_ja_catalog(context: str | None, text: str) -> bool:
    """Whether the compiled ja catalog has a (non-fuzzy, non-empty) entry."""
    from django.utils.translation import trans_real

    key = f"{context}\x04{text}" if context else text
    try:
        trans_real.translation("ja")._catalog[key]
    except KeyError:
        return False
    return True


def _has_japanese(text: str) -> bool:
    return any("぀" <= ch <= "ヿ" or "一" <= ch <= "鿿" for ch in text)


def test_the_public_apps_have_labels_and_hints():
    # Arrange
    at_least = 20

    # Act
    texts = _app_texts()

    # Assert
    assert len(texts) >= at_least


def test_every_app_label_and_hint_is_marked_for_the_catalog():
    # Arrange
    marked = _marked()

    # Act
    unmarked = [
        f"{app}: {text}"
        for app, context, text in _app_texts()
        if (context, text) not in marked
    ]

    # Assert
    assert unmarked == [], "not in any i18n_strings.py:\n" + "\n".join(unmarked)


@pytest.mark.usefixtures("compiled_catalogs")
def test_every_app_label_and_hint_has_a_japanese_translation():
    # Arrange
    texts = sorted({(context or "", text) for _app, context, text in _app_texts()})

    # Act
    missing = [text for context, text in texts if not _in_ja_catalog(context, text)]

    # Assert
    assert missing == [], "no ja msgstr (missing, empty or fuzzy):\n" + "\n".join(
        missing
    )


@pytest.mark.usefixtures("compiled_catalogs")
def test_app_row_descriptions_read_in_japanese_in_the_japanese_ui():
    # Arrange
    from apps.infra.workspace_app.capabilities import app_rows

    # Act
    with translation.override("ja"):
        rows = app_rows()
    english = [
        f"{row['id']}: {row['description']}"
        for row in rows
        if row["description"] and not _has_japanese(row["description"])
    ]

    # Assert
    assert english == [], "app rows not in Japanese:\n" + "\n".join(english)


@pytest.mark.usefixtures("compiled_catalogs")
def test_the_projects_row_reads_in_japanese():
    # Arrange
    from apps.infra.workspace_app.capabilities import app_rows

    # Act
    with translation.override("ja"):
        row = next(row for row in app_rows() if row["id"] == "my_projects")

    # Assert
    assert (row["title"], row["description"]) == (
        "マイプロジェクト",
        "ユーザーのダッシュボード：プロフィール、プロジェクト、現在のプロジェクトの作業環境。",
    )


# EOF
