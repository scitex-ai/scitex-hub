"""A deletion whose last step failed can be finished.

The database rows go last, and only when no step has failed. The step's own
failure on an earlier attempt counted as well: the account stayed switched off
and no retry ever touched its rows again.
"""

from __future__ import annotations

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection

from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    delete_user_account,
)

from .test_account_deletion import DeletionTestBase


class DatabaseStepFailureTest(DeletionTestBase):
    """A table this code does not know points at the person, then is emptied."""

    def setUp(self):
        super().setUp()
        with connection.cursor() as cursor:
            cursor.execute(
                "CREATE TABLE unknown_here (user_id integer REFERENCES auth_user (id))"
            )
            cursor.execute("INSERT INTO unknown_here VALUES (%s)", [self.user.pk])
        try:
            delete_user_account(self.user)
        except AccountDeletionIncomplete as incomplete:
            self.record = incomplete.record
        else:
            self.fail("a deletion that left the person's row reported success")

    def _empty_the_table(self):
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM unknown_here")

    def test_only_the_database_step_has_failed(self):
        # Arrange
        record = self.record
        # Act
        failed = record.failed_steps()
        # Assert
        assert failed == ["database"]

    def test_asking_again_finishes_the_deletion(self):
        # Arrange
        self._empty_the_table()
        # Act
        record = delete_user_account(self.user)
        # Assert
        assert (
            record.pk,
            record.status,
            record.failed_steps(),
            User.objects.filter(username="leaver").exists(),
        ) == (self.record.pk, "completed", [], False)

    def test_the_operator_command_finishes_the_deletion(self):
        # Arrange
        self._empty_the_table()
        # Act
        call_command("purge_deleted_user", "--all-failed", stdout=StringIO())
        # Assert
        assert not User.objects.filter(username="leaver").exists()

    def test_a_cause_that_is_still_there_fails_again(self):
        # Arrange
        user = self.user
        # Act
        try:
            record = delete_user_account(user)
        except AccountDeletionIncomplete as incomplete:
            record = incomplete.record
        # Assert
        assert (record.status, record.failed_steps(), record.attempts) == (
            "failed",
            ["database"],
            2,
        )
