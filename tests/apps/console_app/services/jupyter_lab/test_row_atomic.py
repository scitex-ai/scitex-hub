"""Review N1: config writes are atomic; a stale status refresh undoes nothing.

The status poll loads a row, then spends seconds in squeue and the health
probe before it writes. Each test commits another writer's change inside
that window (the exact interleaving of a concurrent request), then lets the
stale refresh finish, and checks the other change survived. Real fake-SLURM
on PATH and a real loopback server answering the probe.
"""

from __future__ import annotations

import pytest
from django.contrib.auth.signals import user_logged_out

from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.jupyter_lab import refresh_status
from apps.workspace.console_app.services.jupyter_lab._origin import (
    OriginRefused,
    mint_handoff,
    redeem_handoff,
)

from .conftest import jupyter_settings, make_service

pytestmark = pytest.mark.django_db

LABEL = "b" * 26


@pytest.fixture
def slurm(settings, fake_slurm, upstream, closed_port):
    jupyter_settings(settings, [upstream.port, closed_port])
    settings.SCITEX_HUB_JUPYTER_HANDOFF_KEY = "k" * 40
    return fake_slurm


def _service(project, upstream, status="starting"):
    return make_service(
        project, upstream.port, status=status, fresh=False, origin_label=LABEL
    )


def _db(service):
    return ProjectService.objects.get(pk=service.pk)


@pytest.fixture
def redeemed_then_stale_refresh(slurm, project, upstream):
    """The poll loaded the row while a hand-off was pending; the browser
    redeemed the token; then the poll wrote back. Returns (service, token)."""
    service = _service(project, upstream)
    token = mint_handoff(service, project.owner)
    stale = _db(service)
    redeem_handoff(token, LABEL)
    refresh_status(stale)
    return service, token


def test_a_used_handoff_nonce_stays_consumed_after_a_stale_refresh(
    redeemed_then_stale_refresh,
):
    # Arrange
    service, _ = redeemed_then_stale_refresh
    # Act
    config = _db(service).config
    # Assert
    assert "handoff_nonce" not in config


def test_a_used_handoff_token_cannot_be_replayed_after_a_stale_refresh(
    redeemed_then_stale_refresh,
):
    # Arrange
    _, token = redeemed_then_stale_refresh
    # Act
    # Assert
    with pytest.raises(OriginRefused):
        redeem_handoff(token, LABEL)


def test_a_logout_revocation_survives_a_stale_refresh(slurm, project, upstream):
    # Arrange: the poll loaded the row; the user logged out meanwhile.
    service = _service(project, upstream)
    stale = _db(service)
    user_logged_out.send(sender=type(project.owner), request=None, user=project.owner)
    # Act
    refresh_status(stale)
    # Assert
    assert _db(service).config.get("cookie_gen") == 1


def test_a_stale_refresh_does_not_resurrect_a_stopped_row(slurm, project, upstream):
    # Arrange: the poll loaded a starting row; a stop committed meanwhile.
    service = _service(project, upstream)
    stale = _db(service)
    ProjectService.objects.filter(pk=service.pk).update(status="stopped")
    # Act
    status = refresh_status(stale)
    # Assert: the probe still answers, but a final row stays final.
    assert (status, _db(service).status) == ("stopped", "stopped")


def test_the_refresh_keeps_its_own_keys(slurm, project, upstream):
    # Arrange
    service = _service(project, upstream)
    # Act
    refresh_status(_db(service))
    # Assert
    config = _db(service).config
    assert (config["healthy"], config["checked_at"] > 0) == (True, True)


def test_bumps_from_stale_copies_all_count(slurm, project, upstream):
    # Arrange: two writers holding the same stale copy.
    from apps.workspace.console_app.services.jupyter_lab._row import update_service

    service = _service(project, upstream)
    first, second = _db(service), _db(service)
    # Act
    update_service(first, bump=["cookie_gen"])
    update_service(second, bump=["cookie_gen"])
    # Assert
    assert _db(service).config["cookie_gen"] == 2
