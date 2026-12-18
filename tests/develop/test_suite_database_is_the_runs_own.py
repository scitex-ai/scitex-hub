"""The suite's database is this run's own (tests/_test_postgres.py).

Guards the operator rule of 2026-12-16: a test run creates a temporary
database for itself, isolated from parallel runs, workers and agents, and
never reaches a shared, development, production or fleet database.
"""

import os

import pytest
from django.conf import settings
from django.db import connection

from tests import _test_postgres


def test_django_test_database_name_carries_this_runs_id_and_worker():
    # Arrange
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    expected = _test_postgres.run_database_name()
    if worker:
        expected = f"{expected}_{worker}"
    # Act
    configured = settings.DATABASES["default"]["TEST"]["NAME"]
    # Assert
    assert configured == expected


@pytest.fixture
def own_server():
    if os.environ.get(_test_postgres.MODE_ENV, "ephemeral") != "ephemeral":
        pytest.skip("external mode: the workflow's service container is the server")
    return os.environ[_test_postgres.SERVER_ENV]


def test_ephemeral_run_points_django_at_its_own_server(own_server):
    # Arrange
    db = settings.DATABASES["default"]
    # Act
    address = f"{db['HOST']}:{db['PORT']}"
    # Assert
    assert address == own_server


def test_ephemeral_run_points_the_store_dsn_at_its_own_server(own_server):
    # Arrange
    store = os.environ["SCITEX_STORE_DSN"]
    # Act
    address = store.split("@", 1)[1].split("/", 1)[0]
    # Assert
    assert address == own_server


@pytest.mark.django_db
def test_connected_database_is_the_runs_test_database():
    # Arrange
    expected = settings.DATABASES["default"]["TEST"]["NAME"]
    # Act
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        (current,) = cursor.fetchone()
    # Assert
    assert current == expected
