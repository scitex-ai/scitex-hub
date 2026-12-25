"""The rename confirm and its messages speak the user's language.

Paired checks (see test_i18n_hub_chrome.py): a Japanese assertion with its
English control. Catalogues are compiled in-process (``*.mo`` is gitignored).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from django.utils import translation
from django.utils.translation import gettext

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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
    ("language", "msgid", "expected"),
    [
        (
            "ja",
            "Rename this project to “{name}”?",
            "このプロジェクトの名前を「{name}」に変更しますか？",
        ),
        ("en", "Rename this project to “{name}”?", "Rename this project to “{name}”?"),
        (
            "ja",
            "Confirm the rename to change the project's URL.",
            "プロジェクトの URL を変えるには、名前の変更を確認してください。",
        ),
    ],
)
def test_rename_texts_are_translated(language, msgid, expected):
    with translation.override(language):
        assert gettext(msgid) == expected
