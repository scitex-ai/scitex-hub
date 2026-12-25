"""audit_compute_uids lists host collisions and reissues live ones; never reuses a uid.

Real database; the host's /etc is a scratch dir read through
``SCITEX_HUB_HOST_ETC_DIRS``, exactly as the hub reads the mounted host files.
"""

import json
import os
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.checks import run_checks
from django.core.management import call_command

from apps.workspace.console_app.models import ComputeIdentity
from apps.workspace.console_app.services.compute_user import COMPUTE_UID_MIN

UID = COMPUTE_UID_MIN
pytestmark = pytest.mark.django_db


@pytest.fixture
def host_with_collisions(tmp_path):
    """alice (live) and a deleted user's row both collide with host accounts."""
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "passwd").write_text(
        f"scitex-u{UID}:x:{UID}:{UID}:scitex-hub compute uid (t0alice):/nonexistent:/usr/sbin/nologin\n"
        f"scitex-u{UID + 1}:x:{UID + 1}:{UID + 1}:scitex-hub compute uid (t0bob):/nonexistent:/usr/sbin/nologin\n"
    )
    (etc / "group").write_text(
        f"scitex-u{UID}:x:{UID}:\nscitex-u{UID + 1}:x:{UID + 1}:\n"
    )
    before = os.environ.get("SCITEX_HUB_HOST_ETC_DIRS")
    os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = str(etc)
    alice = User.objects.create_user("alice")
    ComputeIdentity.objects.create(user=alice, username="alice", uid=UID, gid=UID)
    ComputeIdentity.objects.create(user=None, username="gone", uid=UID + 1, gid=UID + 1)
    yield alice
    if before is None:
        os.environ.pop("SCITEX_HUB_HOST_ETC_DIRS", None)
    else:
        os.environ["SCITEX_HUB_HOST_ETC_DIRS"] = before


def _audit(*args) -> tuple[dict, int]:
    out = StringIO()
    code = 0
    try:
        call_command("audit_compute_uids", "--json", *args, stdout=out)
    except SystemExit as exc:
        code = exc.code
    return json.loads(out.getvalue()), code


def test_a_live_collision_is_reported(host_with_collisions):
    # Arrange
    expected = [UID]
    # Act
    report, _ = _audit()
    # Assert
    assert [c["uid"] for c in report["live_collisions"]] == expected


def test_a_retired_collision_is_reported_separately(host_with_collisions):
    # Arrange
    expected = [UID + 1]
    # Act
    report, _ = _audit()
    # Assert
    assert [c["uid"] for c in report["retired_collisions"]] == expected


def test_the_report_exits_nonzero_while_a_live_collision_remains(host_with_collisions):
    # Arrange
    expected = 1
    # Act
    _, code = _audit()
    # Assert
    assert code == expected


def test_the_report_changes_nothing(host_with_collisions):
    # Arrange
    before = list(ComputeIdentity.objects.values_list("uid", "user_id").order_by("uid"))
    # Act
    _audit()
    # Assert
    assert (
        list(ComputeIdentity.objects.values_list("uid", "user_id").order_by("uid"))
        == before
    )


def test_reissue_gives_the_live_user_a_host_free_uid(host_with_collisions):
    # Arrange
    alice = host_with_collisions
    # Act
    _audit("--reissue")
    # Assert
    assert ComputeIdentity.objects.get(user=alice).uid == UID + 2


def test_reissue_keeps_the_old_uid_reserved(host_with_collisions):
    # Arrange
    reserved = UID
    # Act
    _audit("--reissue")
    # Assert
    assert ComputeIdentity.objects.get(uid=reserved).user_id is None


def test_after_reissue_the_audit_is_clean(host_with_collisions):
    # Arrange
    _audit("--reissue")
    # Act
    _, code = _audit()
    # Assert
    assert code == 0


def test_the_startup_check_warns_about_a_live_collision(host_with_collisions):
    # Arrange
    databases = ["default"]
    # Act
    ids = [m.id for m in run_checks(tags=["compute"], databases=databases)]
    # Assert
    assert ids == ["console_app.W020"]
