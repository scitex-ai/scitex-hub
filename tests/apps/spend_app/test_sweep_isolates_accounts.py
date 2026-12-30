"""One account can never stop a scheduled per-account sweep.

An account whose username cannot name its workspace (empty, ``..``, a
separator) is skipped as ``invalid_username`` and counted; an account whose
step raises is skipped and counted; everyone else is still swept. The storage
guard itself still refuses to scan ``data/users`` for such a username.

Real models, a real tmp filesystem, the real Celery task body — no mocks.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_included_credit")]


@pytest.fixture
def base_dir(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    (tmp_path / "data" / "users").mkdir(parents=True)
    return tmp_path


def _recent_user(django_user_model, username, *, base_dir):
    user = django_user_model.objects.create_user(
        username=username or "placeholder",
        email=f"{username or 'blank'}@example.org",
        password="pw-test-only",  # pragma: allowlist secret
    )
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    if not username:  # create_user refuses an empty username; real rows have one
        django_user_model.objects.filter(pk=user.pk).update(username="")
        user.refresh_from_db()
    else:
        (base_dir / "data" / "users" / username).mkdir(exist_ok=True)
    return user


# ------------------------------------------------------------ the spend sweep


def test_the_hourly_sweep_skips_an_empty_username_and_sweeps_everyone_else(
    django_user_model, base_dir
):
    # Arrange
    from apps.infra.spend_app.tasks import sweep_all_spend

    normal = [
        _recent_user(django_user_model, n, base_dir=base_dir) for n in ("ana", "ben")
    ]
    blank = _recent_user(django_user_model, "", base_dir=base_dir)
    # Act
    result = sweep_all_spend()
    # Assert
    assert (result["swept"], result["invalid_username"], result["failed"]) == (
        len(normal),
        1,
        0,
    ), (blank.pk, result)


def test_the_skip_warning_names_the_account_id_and_reason_only(
    django_user_model, base_dir, caplog
):
    # Arrange
    from apps.infra.spend_app.tasks import sweep_all_spend

    _recent_user(django_user_model, "ana", base_dir=base_dir)
    blank = _recent_user(django_user_model, "", base_dir=base_dir)
    # Act
    with caplog.at_level(logging.WARNING, logger="scitex"):
        sweep_all_spend()
    skips = [
        r.getMessage() for r in caplog.records if "per_user_skip" in r.getMessage()
    ]
    # Assert
    assert skips == [
        f"per_user_skip loop=spend_sweep user_id={blank.pk} reason=invalid_username"
    ]


def test_the_sweep_logs_no_email_address(django_user_model, base_dir, caplog):
    # Arrange
    from apps.infra.spend_app.tasks import sweep_all_spend

    _recent_user(django_user_model, "ana", base_dir=base_dir)
    _recent_user(django_user_model, "", base_dir=base_dir)
    # Act
    with caplog.at_level(logging.DEBUG, logger="scitex"):
        sweep_all_spend()
    # Assert
    assert "@example.org" not in caplog.text


# ---------------------------------------------------------------- dunning


def test_one_broken_past_due_account_does_not_stop_the_reminders(
    django_user_model, base_dir
):
    # Arrange
    from apps.infra.spend_app.models import BillingAccountState
    from apps.infra.spend_app.services import dunning

    now = timezone.now()
    good = _recent_user(django_user_model, "ana", base_dir=base_dir)
    broken = _recent_user(django_user_model, "ben", base_dir=base_dir)
    BillingAccountState.objects.create(
        user=good,
        state="past_due",
        past_due_since=now - timedelta(days=4),
        grace_until=now + timedelta(days=10),
    )
    # A past-due row with no start date cannot be dated: its step raises.
    BillingAccountState.objects.create(user=broken, state="past_due")
    # Act
    tally = dunning.sweep_all(now=now)
    # Assert
    assert (
        tally.done,
        dict(tally.skipped),
        BillingAccountState.objects.get(user=good).reminders_sent > 0,
    ) == (
        1,
        {"TypeError": 1},
        True,
    )


# ------------------------------------------------------- the storage command


def test_grandfather_storage_skips_an_empty_username_and_counts_it(
    django_user_model, base_dir
):
    # Arrange
    _recent_user(django_user_model, "ana", base_dir=base_dir)
    _recent_user(django_user_model, "", base_dir=base_dir)
    out = StringIO()
    # Act
    call_command("grandfather_storage", stdout=out)
    # Assert
    assert "skipped: {'invalid_username': 1}" in out.getvalue()


# ------------------------------------------------------------- the guard


@pytest.mark.parametrize("username", ["", ".", "..", "a/b", "../x", "a\x00b"])
def test_the_storage_guard_still_refuses_a_username_that_is_not_one_directory(
    username, base_dir
):
    # Arrange
    from types import SimpleNamespace

    from apps.infra.spend_app.services.storage_scan import workspace_root

    # Act
    with pytest.raises(ValueError) as refused:
        workspace_root(SimpleNamespace(username=username))
    # Assert
    assert "data/users" in str(refused.value)


def test_the_storage_guard_never_scans_the_users_root_for_an_empty_username(
    base_dir,
):
    # Arrange
    from types import SimpleNamespace

    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    (base_dir / "data" / "users" / "someone" / "big.bin").parent.mkdir(parents=True)
    (base_dir / "data" / "users" / "someone" / "big.bin").write_bytes(b"x" * 100)
    # Act
    with pytest.raises(ValueError) as refused:
        user_storage_bytes(SimpleNamespace(username=""))
    # Assert
    assert "data/users" in str(refused.value)


def test_the_shape_check_agrees_with_the_guard():
    # Arrange
    from apps.infra.spend_app.services.storage_scan import username_names_a_workspace

    names = ["ana", "a.b", "", ".", "..", "a/b", None]
    # Act
    verdicts = [username_names_a_workspace(n) for n in names]
    # Assert
    assert verdicts == [True, True, False, False, False, False, False]
