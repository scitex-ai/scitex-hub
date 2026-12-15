#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""/new/ answers a Create click at once: the button carries its busy label.

Creating a template project takes seconds (UX journey S11). create.ts swaps
the button's text for a spinner and ``data-busy-label`` on submit, so the label
must be on the button and translated like the rest of the page.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import translation

BUTTON = re.compile(r'<button[^>]*id="create-submit-btn"[^>]*>', re.S)
PROJECT_ROOT = Path(__file__).resolve().parents[5]


@pytest.fixture(scope="module", autouse=True)
def compiled_catalogs():
    """Compile locale/**/*.po -> .mo (gitignored) before the JA assertion."""
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    translation.trans_real._translations.clear()
    yield


class CreateSubmitFeedbackMarkupTest(TestCase):
    def setUp(self):
        self.data_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.data_root.cleanup)
        override = override_settings(BASE_DIR=self.data_root.name)
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user("submit-fb-owner", password="pw-12345678")
        self.client.force_login(self.user)

    def _button(self):
        html = self.client.get("/new/").content.decode()
        match = BUTTON.search(html)
        assert match is not None, "submit button missing from /new/"
        return match.group(0), html

    def test_submit_button_carries_busy_label(self):
        # Arrange
        expected = 'data-busy-label="Creating your project…"'

        # Act
        button, _ = self._button()

        # Assert
        assert expected in button

    def test_progress_panel_is_rendered_hidden(self):
        # Arrange
        panel = re.compile(r'id="create-progress"[^>]*\bhidden\b', re.S)

        # Act
        _, html = self._button()

        # Assert
        assert panel.search(html) is not None

    def test_progress_panel_carries_plain_step_texts(self):
        # Arrange: create.ts shows these one after another while the POST runs.
        panel = re.compile(r'<div[^>]*id="create-progress"[^>]*>', re.S)
        expected = (
            "Setting up the repository…|Copying the template…"
            "|Saving the first version…|Almost ready…"
        )

        # Act
        _, html = self._button()
        match = panel.search(html)

        # Assert
        assert match is not None and f'data-steps="{expected}"' in match.group(0)

    def test_busy_label_has_japanese_translation(self):
        # Arrange
        with translation.override("ja"):
            # Act
            label = translation.gettext("Creating your project…")

        # Assert
        assert label == "プロジェクトを作成しています…"
