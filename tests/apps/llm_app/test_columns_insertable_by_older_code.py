"""The previous release can still write its rows after a rollback.

It does not name the columns a newer release added, so each needs a default in
the database itself (see tests/apps/workspace_app, same file name).
"""

import json
import uuid

import pytest
from django.contrib.auth.models import User
from django.db import connection

from apps.infra.accounts_app.models import UserProfile
from apps.infra.llm_app.models import AssistantStep, ChatMessage, ChatSession


def _user():
    return User.objects.create_user(username="older-code", email="o@example.com")


def _profile():
    return UserProfile.objects.get_or_create(user=_user())[0]


def _step():
    return AssistantStep.objects.create(
        user=_user(), turn_id=uuid.uuid4(), kind="action", name="a", status="ok"
    )


def _message():
    session = ChatSession.objects.create(user=_user())
    return ChatMessage.objects.create(session=session, role="user", text="hello")


def _written_again_without(row, column):
    """Delete *row*, insert it as code that has no *column* would; its value."""
    table = connection.ops.quote_name(row._meta.db_table)
    with connection.cursor() as cur:
        cur.execute(f"SELECT * FROM {table} WHERE id = %s", [row.pk])
        names = [c[0] for c in cur.description]
        kept = {n: v for n, v in zip(names, cur.fetchone()) if n != column}
        cur.execute(f"DELETE FROM {table} WHERE id = %s", [row.pk])
        cols = ", ".join(connection.ops.quote_name(n) for n in kept)
        marks = ", ".join(["%s"] * len(kept))
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in kept.values()]
        cur.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", values)
    return getattr(type(row).objects.get(pk=row.pk), column)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "make, column, value",
    [
        (_profile, "assistant_chat_only", False),
        (_step, "result_text", ""),
        (_step, "cached_tokens", None),
        (_message, "context_usage", {}),
    ],
)
def test_a_row_without_the_new_column_is_inserted(make, column, value):
    # Arrange
    row = make()
    # Act
    stored = _written_again_without(row, column)
    # Assert
    assert stored == value
