#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The hub owns its user data directories and never changes their ownership.

``ensure_user_data_dir`` replaced a step that ran ``chown -R 100000+pk`` and
``chmod 700`` on ``data/users/<username>``. As the web process that step always
failed (no privilege), and where it did succeed it locked the hub out of the
directory it serves. These tests pin the replacement contract with real
directories: create as the hub, leave existing metadata alone, run no external
ownership tool, and report a directory the hub cannot use.
"""

import logging
import os
import stat

import pytest
from django.contrib.auth.models import User

from apps.infra.accounts_app.services.unix_user import ensure_user_data_dir

LOGGER = "apps.infra.accounts_app.services.unix_user"


@pytest.fixture
def data_users(tmp_path, settings):
    """An empty ``<BASE_DIR>/data/users`` root in a temporary BASE_DIR."""
    # Arrange
    settings.BASE_DIR = str(tmp_path)
    root = tmp_path / "data" / "users"
    root.mkdir(parents=True)
    # Act
    # Assert
    return root


pytestmark = pytest.mark.django_db


def _user(username="alice", pk=42):
    # A real, active account: provisioning refuses users that do not exist.
    user, _ = User.objects.get_or_create(username=username)
    return user


def _mode(path):
    return stat.S_IMODE(path.stat().st_mode)


class TestNewDirectory:
    def test_missing_directory_is_created(self, data_users):
        # Arrange
        user = _user()
        # Act
        ok = ensure_user_data_dir(user)
        # Assert
        assert ok is True and (data_users / "alice").is_dir()

    def test_created_directory_belongs_to_the_hub_process(self, data_users):
        # Arrange
        user = _user()
        # Act
        ensure_user_data_dir(user)
        # Assert
        assert (data_users / "alice").stat().st_uid == os.geteuid()


class TestExistingDirectoryIsLeftAlone:
    @pytest.mark.parametrize("mode", [0o700, 0o750, 0o711, 0o755])
    def test_existing_mode_is_not_changed(self, data_users, mode):
        # Arrange
        target = data_users / "alice"
        target.mkdir()
        target.chmod(mode)
        # Act
        ok = ensure_user_data_dir(_user())
        # Assert
        assert ok is True and _mode(target) == mode

    def test_existing_contents_keep_their_mode(self, data_users):
        # Arrange
        private = data_users / "alice" / "proj" / "secret.txt"
        private.parent.mkdir(parents=True)
        private.write_text("x")
        private.chmod(0o600)
        # Act
        ensure_user_data_dir(_user())
        # Assert
        assert _mode(private) == 0o600


class TestNoOwnershipToolIsRun:
    def test_a_chown_on_the_path_is_never_executed(
        self, data_users, tmp_path, monkeypatch
    ):
        """A recording ``chown``/``chmod`` first on PATH must stay untouched."""
        # Arrange
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        marker = tmp_path / "tool-was-run"
        for tool in ("chown", "chmod"):
            script = bin_dir / tool
            script.write_text(f"#!/bin/sh\necho {tool} >> {marker}\n")
            script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        # Act
        ok = ensure_user_data_dir(_user())
        # Assert
        assert ok is True and not marker.exists()


class TestUnusableDirectoryIsReported:
    @pytest.fixture
    def locked(self, data_users):
        # Arrange
        if os.geteuid() == 0:
            pytest.skip("running as root — permission bits are not enforced")
        target = data_users / "alice"
        target.mkdir()
        target.chmod(0o000)
        # Act
        yield target
        # Assert
        target.chmod(0o755)

    def test_returns_false(self, locked):
        # Arrange
        user = _user()
        # Act
        ok = ensure_user_data_dir(user)
        # Assert
        assert ok is False

    def test_error_names_the_path_and_the_hub_uid(self, locked, caplog):
        # Arrange
        caplog.set_level(logging.ERROR, logger=LOGGER)
        # Act
        ensure_user_data_dir(_user())
        # Assert
        message = caplog.text
        assert str(locked) in message and f"uid {os.geteuid()}" in message

    def test_mode_of_the_unusable_directory_is_not_widened(self, locked):
        # Arrange
        user = _user()
        # Act
        ensure_user_data_dir(user)
        # Assert
        assert _mode(locked) == 0o000


# EOF
