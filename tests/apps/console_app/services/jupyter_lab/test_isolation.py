"""The fail-closed isolation guard: who a JupyterLab job may run as."""

from __future__ import annotations

import pytest

from apps.workspace.console_app.services.compute_user import COMPUTE_UID_BASE
from apps.workspace.console_app.services.jupyter_lab._access import (
    JupyterUnavailable,
    target_for,
)
from apps.workspace.console_app.services.jupyter_lab._isolation import (
    ISOLATION_MARKER,
    JupyterNotIsolated,
    is_isolated_row,
    require_isolated_identity,
    require_isolated_launcher,
)
from apps.workspace.console_app.services.jupyter_lab._settings import load_settings

from .conftest import jupyter_settings, make_service

HUB_UID = 1000


@pytest.mark.parametrize("uid", [COMPUTE_UID_BASE, COMPUTE_UID_BASE + 1])
def test_a_hub_issued_compute_uid_is_accepted(uid):
    # Arrange
    # Act
    accepted = require_isolated_identity(uid, hub_uid=HUB_UID)
    # Assert
    assert accepted == uid


@pytest.mark.parametrize(
    "uid", [0, HUB_UID, COMPUTE_UID_BASE - 1, -1, None, True, str(COMPUTE_UID_BASE)]
)
def test_root_the_hub_and_system_uids_are_refused(uid):
    # Arrange
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated):
        require_isolated_identity(uid, hub_uid=HUB_UID)


def test_the_hubs_own_uid_is_refused_even_inside_the_compute_range():
    # Arrange
    hub_uid = COMPUTE_UID_BASE + 5
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated, match="hub's own uid"):
        require_isolated_identity(hub_uid, hub_uid=hub_uid)


def test_the_hubs_real_euid_is_the_default_comparison():
    # Arrange: the test process's own uid is never a valid job uid.
    import os

    own = os.geteuid()
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated):
        require_isolated_identity(own)


def test_there_is_no_isolated_launcher_in_this_release():
    # Arrange
    # Act
    # Assert
    with pytest.raises(JupyterNotIsolated, match="JupyterLab is disabled"):
        require_isolated_launcher()


def test_a_refusal_is_a_validation_error_so_views_answer_400():
    # Arrange
    from django.core.exceptions import ValidationError

    # Act
    # Assert
    assert issubclass(JupyterNotIsolated, ValidationError)


class _Row:
    def __init__(self, config):
        self.config = config


@pytest.mark.parametrize(
    "config, expected",
    [
        ({"isolation": ISOLATION_MARKER}, True),
        ({}, False),
        (None, False),
        ({"isolation": "none"}, False),
        ({"isolation": ISOLATION_MARKER.upper()}, False),
    ],
)
def test_only_rows_of_the_isolated_launcher_count_as_isolated(config, expected):
    # Arrange
    row = _Row(config)
    # Act
    result = is_isolated_row(row)
    # Assert
    assert result is expected


@pytest.mark.django_db
def test_the_proxy_never_targets_a_row_of_the_removed_launcher(settings, project):
    # Arrange
    jupyter_settings(settings, [18800, 18809])
    service = make_service(project, 18800, isolation=None)
    # Act
    # Assert
    with pytest.raises(JupyterUnavailable, match="isolated launcher"):
        target_for(service, load_settings())


@pytest.mark.django_db
def test_the_proxy_targets_a_row_of_the_isolated_launcher(settings, project):
    # Arrange
    jupyter_settings(settings, [18800, 18809])
    service = make_service(project, 18800)
    # Act
    target = target_for(service, load_settings())
    # Assert
    assert target.port == 18800
