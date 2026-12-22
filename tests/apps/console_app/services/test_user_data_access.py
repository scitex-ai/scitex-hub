"""A data folder is the compute uid's through its group, and nobody else's.

Operator ruling 2026-12-22 (uid 3522, 1a). Measured on dev (compute-03):
``data/users/<user>/proj`` was ``root:root 0755`` under ``/home/ywatanabe``
(``0750``), so the compute uid ``scitex-u<uid>`` could neither traverse to it
nor write in it. Real files in ``tmp_path``; the group used is this test
process's own (a non-root process may give its files a group it is in), and
the root-only cases run when the suite runs as root.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from apps.workspace.console_app.services.user_data_access import (
    DIR_MODE,
    HUB_UMASK,
    ROOT_MODE,
    apply_hub_umask,
    check_owner_home,
    close_to_others,
    file_mode,
    relabel,
    secure_root,
    untraversable_ancestors,
)

#: A compute uid that owns nothing here: every file below is "the Hub's".
OTHER_UID = 20001
ROOT = os.geteuid() == 0


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.lstat(path).st_mode)


def _tree(tmp_path: Path) -> Path:
    """``users/alice`` as the Hub leaves it: folders 0755, files 0644."""
    home = tmp_path / "users" / "alice"
    (home / "proj" / "demo" / "figures").mkdir(parents=True)
    for d in (home, home / "proj", home / "proj" / "demo"):
        Path(d).chmod(0o755)
    (home / "proj" / "demo" / "main.tex").write_text("x")
    Path(home / "proj" / "demo" / "main.tex").chmod(0o644)
    (home / "proj" / "demo" / "run.sh").write_text("#!/bin/sh\n")
    Path(home / "proj" / "demo" / "run.sh").chmod(0o755)
    return home


def _gid() -> int:
    return os.getgid()


class TestFileMode:
    def test_the_hubs_file_gives_the_group_the_owners_bits(self):
        # Arrange
        hubs_file = 0o100644
        # Act
        mode = file_mode(hubs_file, owner_uid=0, uid=OTHER_UID)
        # Assert
        assert mode == 0o660

    def test_an_executable_stays_executable_for_the_group(self):
        # Arrange
        script = 0o100755
        # Act
        mode = file_mode(script, owner_uid=0, uid=OTHER_UID)
        # Assert
        assert mode == 0o770

    def test_the_compute_uids_own_private_key_stays_private(self):
        # Arrange
        key = 0o100600
        # Act
        mode = file_mode(key, owner_uid=OTHER_UID, uid=OTHER_UID)
        # Assert
        assert mode == 0o600

    def test_setuid_never_survives(self):
        # Arrange
        setuid_binary = 0o104755
        # Act
        mode = file_mode(setuid_binary, owner_uid=OTHER_UID, uid=OTHER_UID)
        # Assert
        assert not mode & stat.S_ISUID


class TestRelabel:
    def test_every_folder_is_setgid_group_rwx_closed_to_others(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert {_mode(d) for d in (home, home / "proj", home / "proj" / "demo")} == {
            DIR_MODE
        }

    def test_the_hubs_files_become_group_writable(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert _mode(home / "proj" / "demo" / "main.tex") == 0o660

    def test_everything_gets_the_compute_group(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert {os.lstat(p).st_gid for p in [home, *home.rglob("*")]} == {_gid()}

    def test_a_dry_run_changes_nothing(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        report = relabel(home, OTHER_UID, _gid(), apply=False)
        # Assert
        assert (report.changed, _mode(home)) == (6, 0o755)

    def test_a_second_run_changes_nothing(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Act
        report = relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert (report.changed, report.unchanged) == (0, 6)

    def test_a_symlink_out_of_the_folder_is_never_followed(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        Path(outside).chmod(0o644)
        (home / "proj" / "link").symlink_to(outside)
        # Act
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert _mode(outside) == 0o644

    def test_a_symlinked_folder_is_not_descended(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        Path(elsewhere).chmod(0o755)
        (home / "proj" / "dirlink").symlink_to(elsewhere)
        # Act
        relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert _mode(elsewhere) == 0o755

    def test_a_hard_link_is_left_alone(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        outside = tmp_path / "outside.txt"
        outside.write_text("secret")
        Path(outside).chmod(0o644)
        os.link(outside, home / "proj" / "linked.txt")
        # Act
        report = relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert _mode(outside) == 0o644 and report.skipped == 1

    def test_a_fifo_is_left_alone(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        os.mkfifo(home / "proj" / "pipe", 0o644)
        # Act
        report = relabel(home, OTHER_UID, _gid(), apply=True)
        # Assert
        assert _mode(home / "proj" / "pipe") == 0o644 and report.skipped == 1

    def test_the_folder_itself_may_not_be_a_symlink(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        link = tmp_path / "users" / "mallory"
        link.symlink_to(home)
        # Act
        try:
            relabel(link, OTHER_UID, _gid(), apply=True)
        except OSError:
            pass
        # Assert
        assert _mode(home) == 0o755

    def test_a_symlinked_folder_is_refused(self, tmp_path):
        # Arrange
        link = tmp_path / "mallory"
        link.symlink_to(_tree(tmp_path))
        # Act
        call = lambda: relabel(link, OTHER_UID, _gid(), apply=True)  # noqa: E731
        # Assert
        with pytest.raises(OSError):
            call()

    def test_the_compute_uids_own_file_keeps_its_mode(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        key = home / "proj" / "id_ed25519"
        key.write_text("k")
        Path(key).chmod(0o600)
        # Act (this process is the "compute uid": it owns the key)
        relabel(home, os.geteuid(), _gid(), apply=True)
        # Assert
        assert _mode(key) == 0o600


class TestRoots:
    def test_the_users_root_is_traversable_not_listable(self, tmp_path):
        # Arrange
        root = _tree(tmp_path).parent
        # Act
        secure_root(root)
        # Assert
        assert _mode(root) == ROOT_MODE

    def test_the_workspace_start_repair_secures_root_and_folder(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        check_owner_home(home, OTHER_UID, _gid())
        # Assert
        assert (_mode(home.parent), _mode(home)) == (ROOT_MODE, DIR_MODE)

    def test_an_owner_without_compute_uid_is_closed_to_others(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        # Act
        close_to_others(home)
        # Assert
        assert _mode(home) == DIR_MODE

    def test_a_home_0750_above_the_data_is_reported(self, tmp_path):
        # Arrange (the dev host's /home/ywatanabe, 0750)
        home = _tree(tmp_path)
        Path(tmp_path).chmod(0o750)
        try:
            # Act
            blocked = untraversable_ancestors(home)
        finally:
            Path(tmp_path).chmod(0o755)
        # Assert
        assert tmp_path.resolve() in blocked


class TestHubUmask:
    def test_a_non_root_hub_keeps_its_umask(self):
        # Arrange
        non_root = 1000
        # Act
        previous = apply_hub_umask(euid=non_root)
        # Assert
        assert previous is None

    def test_a_root_hub_writes_group_writable_files(self, tmp_path):
        # Arrange
        previous = apply_hub_umask(euid=0)
        try:
            # Act
            path = tmp_path / "upload.csv"
            path.write_text("a,b\n")
        finally:
            os.umask(previous)
        # Assert
        assert _mode(path) == 0o666 & ~HUB_UMASK


@pytest.mark.skipif(not ROOT, reason="giving a folder to another group needs root")
class TestAsRoot:
    def test_a_root_owned_tree_gets_the_compute_group(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        os.chown(home / "proj" / "demo" / "main.tex", 0, 0)
        # Act
        relabel(home, OTHER_UID, OTHER_UID, apply=True)
        # Assert
        assert os.lstat(home / "proj" / "demo" / "main.tex").st_gid == OTHER_UID

    def test_another_users_file_is_left_alone(self, tmp_path):
        # Arrange
        home = _tree(tmp_path)
        stranger = home / "proj" / "theirs.txt"
        stranger.write_text("x")
        os.chown(stranger, OTHER_UID + 1, OTHER_UID + 1)
        # Act
        report = relabel(home, OTHER_UID, OTHER_UID, apply=True)
        # Assert
        assert os.lstat(stranger).st_gid == OTHER_UID + 1 and report.skipped == 1


class TestRootHubSkeleton:
    """``ensure_workspace_sync`` on a root Hub: the 0755 floor would open the
    folder to every compute uid, so the skeleton is pinned to 2770."""

    def test_the_skeleton_is_closed_to_others(self, tmp_path):
        # Arrange
        from apps.workspace.console_app.views.terminal.workspace import _pin_private

        home = _tree(tmp_path)
        # Act
        _pin_private([home, home / "proj"])
        # Assert
        assert {_mode(home), _mode(home / "proj")} == {DIR_MODE}
