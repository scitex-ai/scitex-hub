"""「初期状態に戻す」 and the tree's delete confirm speak the user's language.

Paired checks (see test_i18n_hub_chrome.py): each Japanese assertion has an
English control, so a missing catalogue entry cannot pass silently. The
catalogues are compiled in-process (``*.mo`` is gitignored).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.template.loader import render_to_string
from django.utils import translation

from apps.infra.project_app.services.project_reset import ResetPlan, describe

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLAN = ResetPlan(
    initial_commit="abc",
    added=["results/fig.txt"],
    restored=["README.md"],
    untracked=[".scitex/seri/"],
    conversations=2,
)


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("ja", "このプロジェクトを初期状態に戻しますか？"),
        ("en", "Reset this project to its initial state?"),
    ],
)
def test_reset_confirm_text_is_in_the_users_language(language, expected):
    with translation.override(language):
        text = describe(PLAN)
    assert (text.splitlines()[0], "results/fig.txt" in text) == (expected, True)


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("ja", "このプロジェクトの AI 会話 2 件をアーカイブし、新しい会話を始める"),
        ("en", "archive 2 AI conversations about this project and start a new one"),
    ],
)
def test_reset_confirm_text_counts_conversations(language, expected):
    with translation.override(language):
        text = describe(PLAN)
    assert f"- {expected}" in text.splitlines()


@pytest.mark.parametrize(
    ("language", "expected"),
    [("ja", "「{name}」を削除しますか？"), ("en", "Delete “{name}”?")],
)
def test_tree_delete_confirm_is_handed_to_the_tree_translated(language, expected):
    with translation.override(language):
        html = render_to_string("global_base_partials/workspace_worktree_tree.html")
    assert f'data-msg-confirm-delete-one="{expected}"' in html
