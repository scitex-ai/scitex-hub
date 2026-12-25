#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rows inserted by code that does not know a newer column still succeed.

A release adds a NOT NULL column; the previous release (still running during
a rollback) inserts rows without naming it. Only a database-level default
makes that work: Django's model ``default`` lives in Python and is dropped
from the column after the migration. Found in the release-8 rollback
rehearsal: the previous release could not create a new user's first-run
row or save feedback.

Each test inserts a row with raw SQL that leaves the column out, exactly as
the previous release's model would, and checks the stored value.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.db import connection

from apps.infra.project_app.models import Project
from apps.infra.workspace_app.models import WorkspaceFeedback
from apps.workspace.apps_app.models import FirstRunProgress


def _user(name):
    return User.objects.create_user(username=name, email=f"{name}@example.com")


def _insert_without(model, values):
    """INSERT naming only ``values`` (column -> value); return the new row id."""
    table = connection.ops.quote_name(model._meta.db_table)
    cols = ", ".join(connection.ops.quote_name(c) for c in values)
    marks = ", ".join(["%s"] * len(values))
    with connection.cursor() as cur:
        cur.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values())
        )
    return model.objects.order_by("-pk").values_list("pk", flat=True).first()


def _stored(model, pk, column):
    table = connection.ops.quote_name(model._meta.db_table)
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT {connection.ops.quote_name(column)} FROM {table} WHERE id = %s",
            [pk],
        )
        raw = cur.fetchone()[0]
    return json.loads(raw) if isinstance(raw, str) else raw


@pytest.mark.django_db
def test_first_run_row_without_acknowledged_steps_is_inserted():
    # Arrange: the previous release's FirstRunProgress columns only
    user = _user("older-code-first-run")
    now = "2026-12-06T00:00:00+00:00"
    values = {
        "user_id": user.pk,
        "completed_steps": "{}",
        "created_at": now,
        "updated_at": now,
    }
    # Act
    pk = _insert_without(FirstRunProgress, values)
    # Assert
    assert _stored(FirstRunProgress, pk, "acknowledged_steps") == {}


@pytest.mark.django_db
def test_feedback_row_without_recent_activity_is_inserted():
    # Arrange: the previous release's WorkspaceFeedback columns only
    user = _user("older-code-feedback")
    values = {
        "author_id": user.pk,
        "kind": "problem",
        "message": "inserted by older code",
        "created_at": "2026-12-06T00:00:00+00:00",
    }
    # Act
    pk = _insert_without(WorkspaceFeedback, values)
    # Assert
    assert _stored(WorkspaceFeedback, pk, "recent_activity") == []


def test_every_json_column_added_not_null_has_a_database_default():
    # Arrange: the columns added in this release cycle
    fields = [
        FirstRunProgress._meta.get_field("acknowledged_steps"),
        WorkspaceFeedback._meta.get_field("recent_activity"),
        Project._meta.get_field("preparing"),
    ]
    # Act
    missing = [f"{f.model.__name__}.{f.name}" for f in fields if not f.has_db_default()]
    # Assert
    assert missing == []
