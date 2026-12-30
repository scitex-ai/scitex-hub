#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Every app action the pane lists reads in Japanese in the Japanese UI.

The 「ここでできること」 list shows each manifest action's title and
description through ``gettext`` (``capabilities.action_rows``), so a text is
Japanese only when ``locale/ja`` has it (not fuzzy, not empty). ``manifest.json``
is data that ``makemessages`` cannot read: each app marks its action texts in
its ``i18n_strings.py`` so the entries are not dropped as unused.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from django.utils import translation

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _manifest_texts() -> list[tuple[Path, str]]:
    """(manifest, text) for every action title and description under apps/."""
    texts = []
    for manifest in sorted((PROJECT_ROOT / "apps").rglob("manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for action in data.get("actions", []):
            for key in ("title", "description"):
                if action.get(key):
                    texts.append((manifest, action[key]))
    return texts


def _marked(app_dir: Path) -> set[str]:
    """The ``gettext_noop`` strings of the app's ``i18n_strings.py``."""
    module = app_dir / "i18n_strings.py"
    if not module.exists():
        return set()
    tree = ast.parse(module.read_text(encoding="utf-8"))
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", "") == "gettext_noop"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }


def test_the_manifests_declare_actions():
    # Arrange
    apps_dir = PROJECT_ROOT / "apps"

    # Act
    texts = [
        text for manifest, text in _manifest_texts() if apps_dir in manifest.parents
    ]

    # Assert
    assert len(texts) >= 10


def test_every_manifest_action_text_is_marked_for_the_catalog():
    # Arrange
    texts = _manifest_texts()

    # Act
    unmarked = [
        f"{manifest.parent.name}: {text}"
        for manifest, text in texts
        if text not in _marked(manifest.parent)
    ]

    # Assert
    assert unmarked == [], "not in the app's i18n_strings.py:\n" + "\n".join(unmarked)


@pytest.mark.usefixtures("compiled_catalogs")
def test_every_manifest_action_text_has_a_japanese_translation():
    # Arrange
    texts = sorted({text for _manifest, text in _manifest_texts()})

    # Act
    with translation.override("ja"):
        missing = [text for text in texts if translation.gettext(text) == text]

    # Assert
    assert missing == [], "no ja msgstr (missing, empty or fuzzy):\n" + "\n".join(
        missing
    )


@pytest.mark.usefixtures("compiled_catalogs")
def test_the_question_an_action_sends_is_japanese_in_the_japanese_ui():
    # Arrange
    from apps.infra.llm_app.templatetags.page_capabilities import how_do_i

    # Act
    with translation.override("ja"):
        prompt = how_do_i(translation.gettext("See your projects"))

    # Assert
    assert prompt == "「自分のプロジェクトを見る」のやり方を教えて"


# EOF
