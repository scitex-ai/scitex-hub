"""The project app's Celery tasks are registered with the worker's app.

Celery's autodiscovery imports ``apps.infra.project_app.tasks``, which is a
package; a sibling ``tasks.py`` module is shadowed by it and never imported.
That is how ``auto_unmount_inactive_remote_projects`` and
``cleanup_stale_mounts`` went unregistered. These tests ask the real Celery app
what it knows after autodiscovery, the same way a worker does at startup.
"""

from __future__ import annotations

import pytest

EXPECTED = [
    "apps.infra.project_app.tasks.expire_guest_access",
    "apps.infra.project_app.tasks.look_for_keys",
    "apps.infra.project_app.tasks.tell_owner_of_keys",
    "apps.infra.project_app.tasks.tell_owners_of_keys",
    "apps.infra.project_app.tasks.auto_unmount_inactive_remote_projects",
    "apps.infra.project_app.tasks.cleanup_stale_mounts",
]


@pytest.fixture(scope="module")
def registered_task_names():
    from config.celery_app import app

    app.loader.import_default_modules()
    return set(app.tasks.keys())


@pytest.mark.parametrize("name", EXPECTED)
def test_the_worker_app_registers_the_task(registered_task_names, name):
    # Arrange
    names = registered_task_names
    # Act
    registered = name in names
    # Assert
    assert registered, f"{name} is not registered with the Celery app"


def test_the_guest_expiry_sweep_is_on_the_beat_schedule():
    # Arrange
    from django.conf import settings

    # Act
    entry = settings.CELERY_BEAT_SCHEDULE.get("expire-guest-access", {})
    # Assert
    assert entry.get("task") == "apps.infra.project_app.tasks.expire_guest_access"
