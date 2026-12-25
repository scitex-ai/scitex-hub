"""A Workspace start/attach checks the top of the data folder, never the tree.

Review of a7dffc8f1: dev holds 14 GB across 187 users, and a relabel walk on
every attach puts unbounded work in the path the user waits on (first start
is already 34-47 s). ``manage.py migrate_user_data --apply`` walks once;
after it, setgid and the Hub's umask 002 keep new entries right, so
``secure_data_folder`` (what ``adopt_compute_identity`` calls on a root
broker) only repairs the owner folder, its ``proj/`` and the root above.

``adopt_compute_identity`` itself also provisions a host account, which a
test cannot do; its data-folder step is ``secure_data_folder``, tested here
on real files. The compute gid used is this process's own group (a non-root
process may give its files a group it is in).
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from apps.workspace.console_app.services.terminal_broker._alloc_identity import (
    secure_data_folder,
)
from apps.workspace.console_app.services.user_data_access import (
    DIR_MODE,
    START_WALK_LIMIT,
    OwnerHomes,
    relabel,
)

UID = 20001
#: A gid this process is not in: a folder with it was never migrated.
FOREIGN_GID = 20002


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


def _homes(tmp_path: Path) -> OwnerHomes:
    hub = tmp_path / "users" / "alice"
    deep = hub / "proj" / "demo" / "a" / "b"
    deep.mkdir(parents=True)
    (deep / "deep.txt").write_text("x")
    return OwnerHomes("alice", hub, Path("/compute/users/alice"))


def _migrated(tmp_path: Path) -> OwnerHomes:
    homes = _homes(tmp_path)
    relabel(homes.hub, UID, os.getgid(), apply=True)
    return homes


class TestMigratedFolder:
    def test_a_deep_file_with_a_wrong_mode_is_left_untouched(self, tmp_path):
        # Arrange
        homes = _migrated(tmp_path)
        deep = homes.hub / "proj" / "demo" / "a" / "b" / "deep.txt"
        Path(deep).chmod(0o644)
        # Act
        secure_data_folder(homes, UID, os.getgid())
        # Assert
        assert _mode(deep) == 0o644

    def test_a_deep_folder_with_a_wrong_mode_is_left_untouched(self, tmp_path):
        # Arrange
        homes = _migrated(tmp_path)
        deep = homes.hub / "proj" / "demo" / "a"
        Path(deep).chmod(0o755)
        # Act
        secure_data_folder(homes, UID, os.getgid())
        # Assert
        assert _mode(deep) == 0o755

    def test_the_owner_folder_is_repaired(self, tmp_path):
        # Arrange
        homes = _migrated(tmp_path)
        Path(homes.hub).chmod(0o770)
        # Act
        secure_data_folder(homes, UID, os.getgid())
        # Assert
        assert _mode(homes.hub) == DIR_MODE

    def test_its_proj_folder_is_repaired(self, tmp_path):
        # Arrange
        homes = _migrated(tmp_path)
        Path(homes.hub / "proj").chmod(0o755)
        # Act
        secure_data_folder(homes, UID, os.getgid())
        # Assert
        assert _mode(homes.hub / "proj") == DIR_MODE

    def test_the_root_above_is_traversable_not_listable(self, tmp_path):
        # Arrange
        homes = _migrated(tmp_path)
        Path(homes.hub.parent).chmod(0o755)
        # Act
        secure_data_folder(homes, UID, os.getgid())
        # Assert
        assert _mode(homes.hub.parent) == 0o711


def _big_unmigrated(tmp_path: Path) -> OwnerHomes:
    homes = _homes(tmp_path)
    many = homes.hub / "proj" / "data"
    many.mkdir()
    for i in range(START_WALK_LIMIT + 1):
        (many / f"{i}.csv").write_text("")
    return homes


class TestNeverMigratedFolder:
    def test_a_big_one_refuses_the_start_naming_the_command(self, tmp_path):
        # Arrange
        homes = _big_unmigrated(tmp_path)
        # Act
        call = lambda: secure_data_folder(homes, UID, FOREIGN_GID)  # noqa: E731
        # Assert
        with pytest.raises(RuntimeError, match="manage.py migrate_user_data"):
            call()

    def test_a_big_one_is_not_changed(self, tmp_path):
        # Arrange
        homes = _big_unmigrated(tmp_path)
        Path(homes.hub).chmod(0o755)
        # Act
        try:
            secure_data_folder(homes, UID, FOREIGN_GID)
        except RuntimeError:
            pass
        # Assert
        assert _mode(homes.hub) == 0o755


def _another_own_group() -> int | None:
    """A group this process is in other than the one its files get."""
    others = [g for g in os.getgroups() if g != os.getegid()]
    return others[0] if others else None


@pytest.mark.skipif(
    os.geteuid() != 0 and _another_own_group() is None,
    reason="relabelling to another group needs root or a second own group",
)
class TestNewOwner:
    def test_a_new_owners_skeleton_is_given_the_compute_group(self, tmp_path):
        # Arrange
        homes = _homes(tmp_path)
        gid = UID if os.geteuid() == 0 else _another_own_group()
        deep = homes.hub / "proj" / "demo" / "a" / "b" / "deep.txt"
        # Act
        secure_data_folder(homes, UID, gid)
        # Assert
        assert os.lstat(deep).st_gid == gid
