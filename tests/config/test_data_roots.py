"""One source of truth for where the Hub keeps user and organisation data.

Operator ruling 2026-12-22 (uid 3522, 1a): the data moves out of the
operator's home. Every reader goes through ``config.data_roots``, so a move
is a setting (``SCITEX_HUB_USER_DATA_ROOT`` / ``SCITEX_HUB_ORG_DATA_ROOT``)
and a mount, never code.
"""

from pathlib import Path

import pytest
from django.test import override_settings

from config.data_roots import (
    UnsafeOwnerName,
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


#: Names whose folder would be the shared root itself, or outside it.
UNSAFE = ["", " ", ".", "..", "../bob", "alice/..", "/etc", "a\0b", " alice"]


@pytest.mark.parametrize("name", UNSAFE)
def test_a_name_that_is_not_one_folder_is_refused_for_a_person(tmp_path, name):
    # Arrange
    with override_settings(USER_DATA_ROOT=tmp_path):
        # Act
        # Assert
        with pytest.raises(UnsafeOwnerName):
            user_data_dir(name)


@pytest.mark.parametrize("name", UNSAFE)
def test_a_name_that_is_not_one_folder_is_refused_for_an_organisation(tmp_path, name):
    # Arrange
    with override_settings(ORG_DATA_ROOT=tmp_path):
        # Act
        # Assert
        with pytest.raises(UnsafeOwnerName):
            org_data_dir(name)


@pytest.mark.parametrize("name", ["alice", "a.b-c_1", "x+y@z", "学生", "seri-01"])
def test_a_usual_name_keeps_its_own_folder(tmp_path, name):
    # Arrange
    with override_settings(USER_DATA_ROOT=tmp_path):
        # Act
        folder = user_data_dir(name)
    # Assert
    assert folder.parent == tmp_path


def test_the_file_jail_of_a_blank_account_is_not_everyones_folder(tmp_path):
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.project_app.services.filesystem.permissions import (
        get_user_data_root,
    )

    with override_settings(USER_DATA_ROOT=tmp_path):
        # Act
        # Assert
        with pytest.raises(UnsafeOwnerName):
            get_user_data_root(User(username=""))


def test_no_data_folder_is_made_for_a_blank_account(tmp_path):
    # Arrange
    from django.contrib.auth.models import User

    from apps.infra.accounts_app.services.unix_user import ensure_user_data_dir

    with override_settings(USER_DATA_ROOT=tmp_path):
        # Act
        usable = ensure_user_data_dir(User(username=""))
    # Assert
    assert usable is False
