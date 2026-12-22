"""One source of truth for where the Hub keeps user and organisation data.

Operator ruling 2026-12-22 (uid 3522, 1a): the data moves out of the
operator's home. Every reader goes through ``config.data_roots``, so a move
is a setting (``SCITEX_HUB_USER_DATA_ROOT`` / ``SCITEX_HUB_ORG_DATA_ROOT``)
and a mount, never code.
"""

from pathlib import Path

from django.test import override_settings

from config.data_roots import (
    org_data_dir,
    orgs_data_root,
    user_data_dir,
    users_data_root,
)


def test_the_default_users_root_is_in_the_hubs_data_folder(tmp_path):
    # Arrange
    with override_settings(BASE_DIR=tmp_path, USER_DATA_ROOT=None):
        # Act
        root = users_data_root()
    # Assert
    assert root == tmp_path / "data" / "users"


def test_the_users_root_is_the_setting_when_set(tmp_path):
    # Arrange
    moved = tmp_path / "srv" / "users"
    with override_settings(USER_DATA_ROOT=moved):
        # Act
        root = users_data_root()
    # Assert
    assert root == moved


def test_organisations_sit_beside_the_users_by_default(tmp_path):
    # Arrange
    moved = tmp_path / "srv" / "users"
    with override_settings(USER_DATA_ROOT=moved, ORG_DATA_ROOT=None):
        # Act
        root = orgs_data_root()
    # Assert
    assert root == tmp_path / "srv" / "organizations"


def test_the_organisations_root_is_its_setting_when_set(tmp_path):
    # Arrange
    orgs = tmp_path / "orgs"
    with override_settings(ORG_DATA_ROOT=orgs):
        # Act
        folder = org_data_dir("lab")
    # Assert
    assert folder == orgs / "lab"


def test_the_project_paths_follow_the_moved_root(tmp_path):
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.project_app.services.filesystem.paths import get_user_base_path

    moved = tmp_path / "srv" / "users"
    with override_settings(USER_DATA_ROOT=moved):
        # Act
        base = get_user_base_path(User(username="alice"))
    # Assert
    assert base == moved / "alice" / "proj"


def test_a_persons_folder_is_named_after_them(tmp_path):
    # Arrange
    with override_settings(USER_DATA_ROOT=tmp_path):
        # Act
        folder = user_data_dir("alice")
    # Assert
    assert folder == Path(tmp_path) / "alice"
