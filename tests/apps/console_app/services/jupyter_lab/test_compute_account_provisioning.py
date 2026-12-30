"""First workspace start provisions the compute account through the REAL host helper.

The helper is the shipped package on a temp socket; its useradd/groupadd/
passwd really edit a scratch etc dir, and the hub reads that same dir as the
host's mounted /etc (``SCITEX_HUB_HOST_ETC_DIRS``). So both sides of the
collision check see one host. The container name-service mirror needs root
and is proven on the dev host.
"""

from __future__ import annotations

import os
from functools import partial

import pytest
from django.contrib.auth.models import User

from apps.workspace.console_app.services.compute_account import ensure_compute_account
from apps.workspace.console_app.services.compute_identity import (
    ComputeIdentityError,
    get_or_allocate_compute_identity,
)

from .real_helper import RealHelper

pytestmark = pytest.mark.django_db


@pytest.fixture
def helper():
    real = RealHelper()
    before = os.environ.get("SCITEX_HUB_HOST_ETC_DIRS")
    os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = str(real.host.etc)
    yield real
    if before is None:
        os.environ.pop("SCITEX_HUB_HOST_ETC_DIRS", None)
    else:
        os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = before
    real.stop()


@pytest.fixture
def wired(settings, helper):
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = helper.socket_path
    return helper


def _passwd(helper) -> str:
    return (helper.host.etc / "passwd").read_text()


def test_first_start_creates_a_locked_nologin_account_for_the_user(wired):
    # Arrange
    identity = get_or_allocate_compute_identity(User.objects.create_user("alice"))
    # Act
    ensure_compute_account(identity)
    # Assert
    line = next(
        ln
        for ln in _passwd(wired).splitlines()
        if ln.startswith(f"scitex-u{identity.uid}:")
    )
    assert (
        line.endswith(
            f":{identity.uid}:{identity.uid}:scitex-hub compute uid (alice):/nonexistent:/usr/sbin/nologin"
        )
        and f"scitex-u{identity.uid}" in (wired.host.etc / "locked").read_text()
    )


def test_a_second_start_creates_nothing(wired):
    # Arrange
    identity = get_or_allocate_compute_identity(User.objects.create_user("alice"))
    ensure_compute_account(identity)
    calls = wired.host.calls()
    # Act
    ensure_compute_account(identity)
    # Assert
    assert wired.host.calls() == calls


@pytest.fixture
def taken(wired):
    """The hub issued a uid; the host meanwhile bound it to someone else."""
    identity = get_or_allocate_compute_identity(User.objects.create_user("alice"))
    wired.host.add_passwd(
        f"scitex-u{identity.uid}:x:{identity.uid}:{identity.uid}:"
        "scitex-hub compute uid (t0alice):/nonexistent:/usr/sbin/nologin"
    )
    return identity


def test_a_uid_the_host_gave_to_another_user_is_refused(taken):
    # Arrange
    identity = taken
    # Act
    act = partial(ensure_compute_account, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match="another hub user"):
        act()


def test_the_helper_is_not_asked_for_a_taken_uid(taken, wired):
    # Arrange
    identity = taken
    # Act
    try:
        ensure_compute_account(identity)
    except ComputeIdentityError:
        pass
    # Assert
    assert "ensure_identity" not in wired.audit_verbs()


def test_new_users_skip_uids_the_helper_already_created(wired):
    # Arrange: a previous database gave the first uids away on this host
    first = get_or_allocate_compute_identity(User.objects.create_user("old"))
    ensure_compute_account(first)
    first.delete()  # the hub table is reset; the host account stays
    # Act
    newcomer = get_or_allocate_compute_identity(User.objects.create_user("newcomer"))
    ensure_compute_account(newcomer)
    # Assert
    assert newcomer.uid != first.uid


def test_without_a_helper_a_missing_account_fails_closed(helper, settings):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = ""
    identity = get_or_allocate_compute_identity(User.objects.create_user("alice"))
    # Act
    act = partial(ensure_compute_account, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match="no compute account"):
        act()


def test_an_unreachable_helper_fails_closed(helper, settings):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_HELPER_SOCKET = helper.socket_path + ".gone"
    identity = get_or_allocate_compute_identity(User.objects.create_user("alice"))
    # Act
    act = partial(ensure_compute_account, identity)
    # Assert
    with pytest.raises(ComputeIdentityError, match="unreachable"):
        act()
