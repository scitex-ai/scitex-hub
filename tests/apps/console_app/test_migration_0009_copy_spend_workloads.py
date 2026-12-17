"""console_app 0009 folds spend_app.WorkloadSession rows into the console table.

Runs the real migrations on the test database: rewind to the state before the
fold, write rows the way both writers used to, migrate forward, then back.

Each migration replay renders the project state through every migration, so
one replay costs tens of seconds. The five tests below used to replay the
round trip once each (17 replays, ~376 s in CI's JUnit). They now share one
round trip (rewind, forward, back, restore: 4 replays) and assert on what it
observed. Every forward and backward step the tests exercised still runs, on
the same rows, and each assertion is unchanged.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

BEFORE = [
    ("console_app", "0008_workloadsession_spend_fields"),
    ("spend_app", "0001_initial"),
]
AFTER = [
    ("console_app", "0009_copy_spend_workloads"),
    ("spend_app", "0002_delete_workloadsession"),
]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def _seed_before_fold(old):
    """Rows as the double write left them, in the pre-fold schema."""
    User = old.get_model("auth", "User")
    Spend = old.get_model("spend_app", "WorkloadSession")
    Console = old.get_model("console_app", "WorkloadSession")
    user = User.objects.create(username="migrated-spender", password="unused")
    now = timezone.now()
    hour_ago = now - timedelta(hours=1)
    # A job written by BOTH writers: one launch, two rows.
    Console.objects.create(
        user_id=user.pk,
        workload="job",
        scheduler="slurm",
        scheduler_job_id="9001",
        host="hub",
        started_at=hour_ago,
    )
    Spend.objects.create(
        user_id=user.pk,
        kind="job",
        cpus=4,
        memory_gb=16,
        max_seconds=7200,
        scheduler_id="9001",
        label="scitex_u_run",
        started_at=hour_ago,
    )
    # A service only spend_app recorded.
    Spend.objects.create(
        user_id=user.pk,
        kind="service",
        scheduler_id="svc-uuid",
        label="tensorboard",
        started_at=hour_ago,
        stopped_at=now,
        stop_reason="user",
    )
    return user.pk


def _console(apps, user_id):
    return apps.get_model("console_app", "WorkloadSession").objects.filter(
        user_id=user_id
    )


@pytest.fixture(scope="module")
def round_trip(django_db_setup, django_db_blocker):
    """Rewind, seed, fold forward, fold back; what each step left behind."""
    seen = {}
    with django_db_blocker.unblock():
        try:
            user_id = _seed_before_fold(_migrate(BEFORE))
            # Forward: the fold.
            new = _migrate(AFTER)
            seen["after_count"] = _console(new, user_id).count()
            job = _console(new, user_id).get(workload="job")
            seen["after_job"] = (job.cpus, job.memory_gb, job.max_seconds, job.label)
            service = _console(new, user_id).get(workload="service")
            seen["after_service"] = (
                service.scheduler,
                service.scheduler_job_id,
                service.stop_reason,
            )
            # Backward: the unfold.
            old = _migrate(BEFORE)
            spend = old.get_model("spend_app", "WorkloadSession").objects.filter(
                user_id=user_id
            )
            seen["back_spend"] = sorted(spend.values_list("kind", "scheduler_id"))
            seen["back_console"] = list(
                _console(old, user_id).values_list("workload", flat=True)
            )
        finally:
            _migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
            # What transactional_db's teardown did after each test.
            call_command("flush", interactive=False, verbosity=0)
    return seen


def test_the_fold_leaves_one_row_per_launch(round_trip):
    # Arrange
    seen = round_trip
    # Act
    count = seen["after_count"]
    # Assert
    assert count == 2


def test_a_job_row_takes_the_spend_rows_allocation(round_trip):
    # Arrange
    seen = round_trip
    # Act
    job = seen["after_job"]
    # Assert
    assert job == (4, 16, 7200, "scitex_u_run")


def test_a_service_only_spend_recorded_is_copied(round_trip):
    # Arrange
    seen = round_trip
    # Act
    service = seen["after_service"]
    # Assert
    assert service == ("local", "svc-uuid", "user")


def test_migrating_back_restores_the_spend_rows(round_trip):
    # Arrange
    seen = round_trip
    # Act
    spend = seen["back_spend"]
    # Assert
    assert spend == [("job", "9001"), ("service", "svc-uuid")]


def test_migrating_back_drops_only_the_rows_the_fold_created(round_trip):
    # Arrange
    seen = round_trip
    # Act
    console = seen["back_console"]
    # Assert
    assert console == ["job"]
