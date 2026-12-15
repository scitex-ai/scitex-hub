"""A compute uid is never one the host already gives to someone else.

Real database (the advisory lock, the unique constraint, SET_NULL rows) and a
real host view: passwd/group/subuid files in a scratch etc dir, read through
``SCITEX_HUB_HOST_ETC_DIRS`` exactly as the hub reads the host's mounted
``/etc``. No patching.
"""

import os
import threading

from functools import partial

import pytest
from django.contrib.auth.models import User
from django.db import connection

from apps.workspace.console_app.models import ComputeIdentity
from apps.workspace.console_app.services import host_accounts
from apps.workspace.console_app.services.compute_identity import (
    ComputeIdentityError,
    find_collisions,
    get_or_allocate_compute_identity,
    retire_and_reissue,
    verify_compute_identity,
)
from apps.workspace.console_app.services.compute_user import COMPUTE_UID_MIN

UID = COMPUTE_UID_MIN


@pytest.fixture
def host_etc(tmp_path):
    etc = tmp_path / "host-etc"
    etc.mkdir()
    (etc / "passwd").write_text("root:x:0:0:root:/root:/bin/bash\n")
    (etc / "group").write_text("root:x:0:\n")
    before = os.environ.get("SCITEX_HUB_HOST_ETC_DIRS")
    os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = str(etc)

    class Etc:
        path = etc

        def add_passwd(self, line):
            with open(etc / "passwd", "a") as fh:
                fh.write(line + "\n")

        def add_group(self, line):
            with open(etc / "group", "a") as fh:
                fh.write(line + "\n")

        def add_helper_account(self, uid, hub_username):
            self.add_passwd(
                f"scitex-u{uid}:x:{uid}:{uid}:{host_accounts.binding_comment(hub_username)}"
                ":/nonexistent:/usr/sbin/nologin"
            )
            self.add_group(f"scitex-u{uid}:x:{uid}:")

    yield Etc()
    if before is None:
        os.environ.pop("SCITEX_HUB_HOST_ETC_DIRS", None)
    else:
        os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = before


def _user(name):
    return User.objects.create_user(username=name)


# -- allocation -------------------------------------------------------------


@pytest.mark.django_db
def test_a_uid_held_by_a_host_account_is_skipped(host_etc):
    # Arrange: the host already gave UID to a helper test user (the dev case)
    host_etc.add_helper_account(UID, "t0alice")
    # Act
    identity = get_or_allocate_compute_identity(_user("newcomer"))
    # Assert
    assert identity.uid == UID + 1


@pytest.mark.django_db
def test_a_uid_whose_gid_is_a_host_group_is_skipped(host_etc):
    # Arrange
    host_etc.add_group(f"staff:x:{UID}:")
    # Act
    identity = get_or_allocate_compute_identity(_user("newcomer"))
    # Assert
    assert identity.uid == UID + 1


@pytest.mark.django_db
def test_a_uid_inside_a_subordinate_range_is_skipped(host_etc):
    # Arrange
    (host_etc.path / "subuid").write_text(f"someone:{UID}:2\n")
    # Act
    identity = get_or_allocate_compute_identity(_user("newcomer"))
    # Assert
    assert identity.uid == UID + 2


@pytest.mark.django_db
def test_a_reset_database_does_not_reissue_host_uids(host_etc):
    # Arrange: the host keeps accounts from before a database reset
    for i in range(3):
        host_etc.add_helper_account(UID + i, f"old{i}")
    # Act
    uids = [get_or_allocate_compute_identity(_user(f"u{i}")).uid for i in range(2)]
    # Assert
    assert uids == [UID + 3, UID + 4]


@pytest.mark.django_db
def test_an_exhausted_range_fails_closed(host_etc):
    # Arrange: every uid up to the top of the range is issued already
    from apps.workspace.console_app.services import compute_identity, compute_user

    ComputeIdentity.objects.create(
        user=None,
        username="last",
        uid=compute_user.COMPUTE_UID_MAX,
        gid=compute_user.COMPUTE_UID_MAX,
    )
    late = _user("late")
    # Act
    act = partial(compute_identity.get_or_allocate_compute_identity, late)
    # Assert
    with pytest.raises(ComputeIdentityError, match='exhausted'):
        act()


@pytest.mark.django_db
def test_a_deleted_users_uid_and_username_are_not_reused(host_etc):
    # Arrange: alice is deleted; a new person signs up with the same name
    alice = _user("alice")
    old = get_or_allocate_compute_identity(alice)
    alice.delete()
    # Act
    new = get_or_allocate_compute_identity(_user("alice"))
    # Assert
    assert new.uid > old.uid and ComputeIdentity.objects.filter(uid=old.uid).exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_concurrent_first_starts_get_distinct_uids(host_etc):
    # Arrange: eight users start at the same moment, each on its own connection
    users = [_user(f"c{i}") for i in range(8)]
    got, errors = [], []

    def start(user):
        try:
            got.append(get_or_allocate_compute_identity(user).uid)
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=start, args=(u,)) for u in users]
    # Act
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # Assert
    assert not errors and len(set(got)) == 8


# -- use-time verification (fail closed) ------------------------------------


@pytest.mark.django_db
def test_a_free_uid_verifies(host_etc):
    # Arrange
    identity = get_or_allocate_compute_identity(_user("alice"))
    # Act
    verified = verify_compute_identity(identity)
    # Assert
    assert verified == identity


@pytest.mark.django_db
def test_the_users_own_helper_account_verifies(host_etc):
    # Arrange
    identity = get_or_allocate_compute_identity(_user("alice"))
    host_etc.add_helper_account(identity.uid, "alice")
    # Act
    verified = verify_compute_identity(identity)
    # Assert
    assert verified == identity


@pytest.mark.django_db
def test_an_account_recorded_for_another_hub_user_is_refused(host_etc):
    # Arrange: issued, then the host binds the same uid to someone else
    identity = get_or_allocate_compute_identity(_user("alice"))
    host_etc.add_helper_account(identity.uid, "t0alice")
    # Act
    act = partial(verify_compute_identity, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match='another hub user'):
        act()


@pytest.mark.django_db
def test_a_login_account_on_the_uid_is_refused(host_etc):
    # Arrange
    identity = get_or_allocate_compute_identity(_user("alice"))
    host_etc.add_passwd(f"intruder:x:{identity.uid}:{identity.uid}::/home/i:/bin/bash")
    # Act
    act = partial(verify_compute_identity, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match='intruder'):
        act()


@pytest.mark.django_db
def test_a_helper_named_account_with_a_shell_is_refused(host_etc):
    # Arrange
    identity = get_or_allocate_compute_identity(_user("alice"))
    host_etc.add_passwd(
        f"scitex-u{identity.uid}:x:{identity.uid}:{identity.uid}:"
        f"{host_accounts.binding_comment('alice')}:/nonexistent:/bin/bash"
    )
    # Act
    act = partial(verify_compute_identity, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match='locked-down'):
        act()


# -- audit ------------------------------------------------------------------


@pytest.mark.django_db
def test_collisions_are_listed_with_live_and_retired_rows(host_etc):
    # Arrange: a live user and a retired row both collide; a clean user does not
    live = ComputeIdentity.objects.create(
        user=_user("live"), username="live", uid=UID + 10, gid=UID + 10
    )
    ComputeIdentity.objects.create(
        user=None, username="gone", uid=UID + 11, gid=UID + 11
    )
    clean = get_or_allocate_compute_identity(_user("clean"))
    host_etc.add_helper_account(UID + 10, "t0alice")
    host_etc.add_helper_account(UID + 11, "t0bob")
    host_etc.add_helper_account(clean.uid, "clean")
    # Act
    found = {(c.uid, c.live) for c in find_collisions()}
    # Assert
    assert found == {(live.uid, True), (UID + 11, False)}


@pytest.mark.django_db
def test_retire_and_reissue_gives_a_fresh_uid_and_keeps_the_old_reserved(host_etc):
    # Arrange
    user = _user("live")
    old = ComputeIdentity.objects.create(user=user, username="live", uid=UID, gid=UID)
    host_etc.add_helper_account(UID, "t0alice")
    # Act
    new = retire_and_reissue(old)
    # Assert
    old.refresh_from_db()
    assert (new.uid != UID, new.user_id, old.user_id) == (True, user.pk, None)
    assert verify_compute_identity(new) == new
