"""Compute accounts: created nologin and locked in no group; anything else refused."""

from __future__ import annotations

import pytest
from scitex_jupyter_helper.accounts import check_account, ensure_identity
from scitex_jupyter_helper.errors import HelperError

UID = 20001


def _code(fn, *args) -> str:
    with pytest.raises(HelperError) as info:
        fn(*args)
    return info.value.code


def test_a_new_identity_creates_a_locked_nologin_account(host):
    # Arrange
    cfg = host.config()
    # Act
    name = ensure_identity(cfg, host.state(), UID, "alice")
    # Assert
    assert name == "scitex-u20001" and check_account(cfg, UID) == name


def test_a_new_identity_runs_groupadd_useradd_and_lock(host):
    # Arrange
    cfg = host.config()
    # Act
    ensure_identity(cfg, host.state(), UID, "alice")
    # Assert
    assert host.calls() == [
        "groupadd 20001 scitex-u20001",
        "useradd 20001 scitex-u20001",
        "passwd -l scitex-u20001",
    ]


def test_ensuring_again_changes_nothing(host):
    # Arrange
    cfg = host.config()
    ensure_identity(cfg, host.state(), UID, "alice")
    before = host.calls()
    # Act
    ensure_identity(cfg, host.state(), UID, "alice")
    # Assert
    assert host.calls() == before


def test_a_uid_bound_to_one_hub_user_is_not_rebound(host):
    # Arrange
    cfg = host.config()
    ensure_identity(cfg, host.state(), UID, "alice")
    # Act
    code = _code(ensure_identity, cfg, host.state(), UID, "mallory")
    # Assert
    assert code == "uid_bound_to_other_user"


@pytest.mark.parametrize("uid", [0, 1000, 19999, 1_000_000])
def test_uids_outside_the_compute_range_are_refused(host, uid):
    # Arrange
    cfg = host.config()
    # Act
    code = _code(ensure_identity, cfg, host.state(), uid, "alice")
    # Assert
    assert code == "uid_out_of_range"


def test_the_hub_uid_is_refused_even_if_configured_low(host):
    # Arrange
    cfg = host.config()
    # Act
    code = _code(check_account, cfg, cfg.hub_uid)
    # Assert
    assert code == "uid_out_of_range"


def test_a_uid_held_by_another_account_is_refused(host):
    # Arrange
    host.add_passwd(f"intruder:x:{UID}:{UID}::/home/intruder:/bin/bash")
    # Act
    code = _code(ensure_identity, host.config(), host.state(), UID, "alice")
    # Assert
    assert code == "uid_taken"


def test_an_account_with_a_shell_is_refused(host):
    # Arrange
    host.add_passwd(f"scitex-u{UID}:x:{UID}:{UID}::/nonexistent:/bin/bash")
    # Act
    code = _code(check_account, host.config(), UID)
    # Assert
    assert code == "has_shell"


def test_an_account_that_gained_a_group_is_refused(host):
    # Arrange
    host.add_passwd(f"scitex-u{UID}:x:{UID}:{UID}::/nonexistent:/usr/sbin/nologin")
    host.add_group(f"docker:x:998:scitex-u{UID}")
    # Act
    code = _code(check_account, host.config(), UID)
    # Assert
    assert code == "has_groups"


def test_an_unlocked_account_is_refused(host):
    # Arrange
    host.add_passwd(f"scitex-u{UID}:x:{UID}:{UID}::/nonexistent:/usr/sbin/nologin")
    # Act
    code = _code(check_account, host.config(), UID)
    # Assert
    assert code == "not_locked"


def test_a_gid_held_by_another_group_is_refused(host):
    # Arrange
    host.add_group(f"staff:x:{UID}:")
    # Act
    code = _code(ensure_identity, host.config(), host.state(), UID, "alice")
    # Assert
    assert code == "gid_taken"
