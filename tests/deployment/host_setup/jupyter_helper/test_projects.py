"""Project dirs: resolved without symlinks, group-labelled, never chmod'd through a link."""

from __future__ import annotations

import os
import stat

import pytest
from scitex_jupyter_helper import acl
from scitex_jupyter_helper.errors import HelperError
from scitex_jupyter_helper.projects import ensure_project

from .conftest import ME, MY_GID

PID = 7


def _cfg(host):
    # The project gid must be a group this non-root test process belongs to.
    return host.config(gid_min=MY_GID, gid_max=MY_GID)


def _ensure(host, cfg=None, **kw):
    args = dict(
        project_id=PID, gid=MY_GID, owner="alice", slug="eeg",
        relabel_tree=False, active_project_ids=set(),
    )  # fmt: skip
    args.update(kw)
    return ensure_project(cfg or _cfg(host), host.state(), **args)


def _code(fn, *args, **kw) -> str:
    with pytest.raises(HelperError) as info:
        fn(*args, **kw)
    return info.value.code


def test_the_project_dir_becomes_setgid_2770(host):
    # Arrange
    path = host.make_project("alice", "eeg")
    # Act
    _ensure(host)
    # Assert
    assert stat.S_IMODE(path.stat().st_mode) == 0o2770


def test_the_project_dir_gets_hub_access_and_default_acls(host):
    # Arrange
    path = host.make_project("alice", "eeg")
    # Act
    _ensure(host)
    # Assert
    entries = acl.decode(os.getxattr(path, acl.DEFAULT))
    assert (acl.USER, 7, ME) in entries and (acl.OTHER, 0, acl.UNDEFINED_ID) in entries


def test_the_project_group_is_created_without_members(host):
    # Arrange
    host.make_project("alice", "eeg")
    # Act
    _ensure(host)
    # Assert
    assert f"sxp-{PID}:x:{MY_GID}:" in (host.etc / "group").read_text().splitlines()


def test_a_symlinked_project_dir_is_refused(host):
    # Arrange
    real = host.make_project("alice", "real")
    os.symlink(real, host.data / "alice" / "proj" / "eeg")
    # Act
    code = _code(_ensure, host)
    # Assert
    assert code == "bad_project_path"


def test_a_symlinked_ancestor_is_refused(host):
    # Arrange
    host.make_project("bob", "eeg")
    os.symlink(host.data / "bob", host.data / "alice")
    # Act
    code = _code(_ensure, host)
    # Assert
    assert code == "bad_project_path"


def test_a_project_not_owned_by_the_hub_is_refused(host):
    # Arrange
    host.make_project("alice", "eeg")
    cfg = host.config(gid_min=MY_GID, gid_max=MY_GID, hub_uid=4321)
    # Act
    code = _code(_ensure, host, cfg)
    # Assert
    assert code == "project_not_hub_owned"


def test_a_gid_outside_the_range_is_refused(host):
    # Arrange
    host.make_project("alice", "eeg")
    # Act
    code = _code(_ensure, host, gid=MY_GID + 1)
    # Assert
    assert code == "gid_out_of_range"


def test_a_gid_inside_a_subid_range_is_refused(host):
    # Arrange
    host.make_project("alice", "eeg")
    cfg = host.config(uid_max=199_999, gid_min=231_100, gid_max=231_200)
    # Act
    code = _code(_ensure, host, cfg, gid=231_150)
    # Assert
    assert code == "gid_in_subid_range"


def test_a_recorded_project_cannot_be_moved_to_another_path(host):
    # Arrange
    host.make_project("alice", "eeg")
    host.make_project("alice", "other")
    _ensure(host)
    # Act
    code = _code(_ensure, host, slug="other")
    # Assert
    assert code == "project_mapping_mismatch"


def test_a_second_project_cannot_take_a_recorded_gid(host):
    # Arrange
    host.make_project("alice", "eeg")
    host.make_project("bob", "x")
    _ensure(host)
    # Act
    code = _code(_ensure, host, project_id=8, owner="bob", slug="x")
    # Assert
    assert code == "gid_or_path_taken"


def test_a_group_with_members_is_refused(host):
    # Arrange
    host.make_project("alice", "eeg")
    host.add_group(f"sxp-{PID}:x:{MY_GID}:mallory")
    # Act
    code = _code(_ensure, host)
    # Assert
    assert code == "group_has_members"


def test_relabel_is_refused_while_a_session_of_the_project_runs(host):
    # Arrange
    host.make_project("alice", "eeg")
    # Act
    code = _code(_ensure, host, relabel_tree=True, active_project_ids={PID})
    # Assert
    assert code == "project_has_active_session"


def test_relabel_gives_files_group_rw_and_no_other_access(host):
    # Arrange
    path = host.make_project("alice", "eeg")
    (path / "sub").mkdir()
    (path / "sub" / "a.py").write_text("x")
    (path / "sub" / "a.py").chmod(0o644)
    # Act
    _ensure(host, relabel_tree=True)
    # Assert
    assert stat.S_IMODE((path / "sub" / "a.py").stat().st_mode) == 0o660


def test_relabel_never_touches_a_file_outside_through_a_symlink(host, tmp_path):
    # Arrange: a canary outside the data root, linked from inside the project.
    path = host.make_project("alice", "eeg")
    canary = tmp_path / "canary"
    canary.write_text("secret")
    canary.chmod(0o604)
    os.symlink(canary, path / "link")
    os.symlink(tmp_path, path / "dirlink")
    # Act
    counts = _ensure(host, relabel_tree=True)
    # Assert
    assert stat.S_IMODE(canary.stat().st_mode) == 0o604 and counts["skipped"] == 2


def test_relabel_skips_files_with_extra_hard_links(host, tmp_path):
    # Arrange
    path = host.make_project("alice", "eeg")
    outside = tmp_path / "outside"
    outside.write_text("x")
    outside.chmod(0o644)
    os.link(outside, path / "hard")
    # Act
    _ensure(host, relabel_tree=True)
    # Assert
    assert stat.S_IMODE(outside.stat().st_mode) == 0o644
