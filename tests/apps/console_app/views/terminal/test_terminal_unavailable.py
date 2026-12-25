"""A server without a terminal image declines terminals quietly and clearly.

A missing base container is a deployment state, not a fault. It used to be
logged at ERROR on every connection attempt (mailed to the admins each time)
and showed the visitor the host paths that were checked. It must be logged at
WARNING and show one plain sentence.
"""

import asyncio
import logging

import pytest

from apps.workspace.console_app.services.terminal_broker._pipeline_status import (
    PipelineStatus,
)
from apps.workspace.console_app.views.terminal import broker_spawn, execution


class _RecordingConsumer:
    """The two consumer calls the decline path makes, recorded."""

    def __init__(self):
        self.sent = []

    async def send(self, text_data):
        self.sent.append(text_data)


@pytest.fixture
def no_terminal_image(tmp_path):
    """A user and project directory, and container paths that do not exist."""
    (tmp_path / "user").mkdir()
    (tmp_path / "project").mkdir()
    return tmp_path


def _select(root):
    missing = str(root / "no-image")
    try:
        execution.select_container(
            root / "user",
            root / "project",
            base_container_path=missing,
            slurm_container_path=missing,
        )
    except execution.ContainerNotFoundError as exc:
        return exc
    return None


def test_missing_image_raises_container_not_found(no_terminal_image):
    # Arrange
    root = no_terminal_image
    # Act
    exc = _select(root)
    # Assert
    assert isinstance(exc, execution.ContainerNotFoundError)


def test_missing_image_is_not_logged_at_error(no_terminal_image, caplog):
    # Arrange
    caplog.set_level(logging.DEBUG)
    # Act
    _select(no_terminal_image)
    # Assert
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_missing_image_is_logged_at_warning_for_the_operator(no_terminal_image, caplog):
    # Arrange
    caplog.set_level(logging.DEBUG)
    # Act
    _select(no_terminal_image)
    # Assert
    assert any(
        r.levelno == logging.WARNING and "NOT FOUND" in r.getMessage()
        for r in caplog.records
    )


def test_user_message_says_terminal_is_not_available(no_terminal_image):
    # Arrange
    root = no_terminal_image
    # Act
    exc = _select(root)
    # Assert
    assert exc.user_message == "Terminal is not available on this server yet."


def test_user_message_names_no_host_path(no_terminal_image):
    # Arrange
    root = no_terminal_image
    # Act
    exc = _select(root)
    # Assert
    assert str(root) not in exc.user_message


def test_expected_pipeline_failure_is_not_logged_at_error(caplog):
    # Arrange
    caplog.set_level(logging.DEBUG)
    pipeline = PipelineStatus()
    pipeline.fail_stage("apptainer", execution.TERMINAL_UNAVAILABLE_MESSAGE)
    # Act
    asyncio.run(
        broker_spawn._send_pipeline_failure(
            _RecordingConsumer(), pipeline, expected=True
        )
    )
    # Assert
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_unexpected_pipeline_failure_stays_at_error(caplog):
    # Arrange: positive control, real faults are still reported
    caplog.set_level(logging.DEBUG)
    pipeline = PipelineStatus()
    pipeline.fail_stage("slurm", "unavailable")
    # Act
    asyncio.run(broker_spawn._send_pipeline_failure(_RecordingConsumer(), pipeline))
    # Assert
    assert any(r.levelno == logging.ERROR for r in caplog.records)


def test_expected_pipeline_failure_still_reaches_the_user():
    # Arrange
    consumer = _RecordingConsumer()
    pipeline = PipelineStatus()
    pipeline.fail_stage("apptainer", execution.TERMINAL_UNAVAILABLE_MESSAGE)
    # Act
    asyncio.run(broker_spawn._send_pipeline_failure(consumer, pipeline, expected=True))
    # Assert
    assert execution.TERMINAL_UNAVAILABLE_MESSAGE in "".join(consumer.sent)


# ---------------------------------------------------------------------------
# Availability follows the image the session runs, not files in a workspace
# ---------------------------------------------------------------------------


@pytest.fixture
def workspace_with_own_image(tmp_path):
    """No base image anywhere, but the project carries its own image path."""
    project = tmp_path / "users" / "alice" / "proj" / "demo"
    (project / ".singularity" / "custom.sif").mkdir(parents=True)
    return tmp_path


def test_selection_still_prefers_a_project_image(workspace_with_own_image):
    # Arrange: positive control for the fixture
    root = workspace_with_own_image
    project = root / "users" / "alice" / "proj" / "demo"
    missing = str(root / "no-image")
    # Act
    chosen = execution.select_container(
        root / "users" / "alice",
        project,
        base_container_path=missing,
        slurm_container_path=missing,
    )
    # Assert
    assert chosen == str(project / ".singularity" / "custom.sif")


def test_base_image_check_ignores_a_project_image(workspace_with_own_image):
    # Arrange
    missing = str(workspace_with_own_image / "no-image")
    # Act
    # Assert
    with pytest.raises(execution.ContainerNotFoundError):
        execution.require_base_container(
            base_container_path=missing, slurm_container_path=missing
        )


def test_base_image_check_returns_the_host_path_when_the_image_exists(tmp_path):
    # Arrange
    image = tmp_path / "current-sandbox"
    image.mkdir()
    # Act
    chosen = execution.require_base_container(
        base_container_path=str(tmp_path / "no-image"),
        slurm_container_path=str(image),
    )
    # Assert
    assert chosen == str(image)


class _SessionConsumer(_RecordingConsumer):
    """A terminal consumer reduced to what the broker spawn path touches."""

    def __init__(self):
        super().__init__()
        from types import SimpleNamespace

        self.project = SimpleNamespace(
            owner=SimpleNamespace(username="alice"), slug="demo", name="demo"
        )
        self.closed_with = None
        self.broker_client = None
        self.screen_session = "scitex-0"

    def _setup_ai_configs(self, *args):
        return None

    async def close(self, code=None):
        self.closed_with = code


@pytest.fixture
def declined_session(workspace_with_own_image, monkeypatch, transactional_db):
    """The broker spawn path run for a workspace that carries its own image."""
    # Arrange
    from django.contrib.auth.models import User

    from apps.workspace.console_app.views.terminal import config

    # Workspace setup (in a worker thread) creates a home only for an
    # existing, active account, so the row must be committed.
    User.objects.create_user(username="alice")

    root = workspace_with_own_image
    missing = str(root / "no-image")
    monkeypatch.setattr(broker_spawn, "USER_DATA_ROOT", root / "users")
    monkeypatch.setattr(config, "BASE_CONTAINER_PATH", missing)
    monkeypatch.setattr(config, "SLURM_CONTAINER_PATH", missing)
    monkeypatch.setattr(config, "SLURM_USER_DATA_ROOT", root / "users")
    monkeypatch.setattr(execution, "SLURM_CONTAINER_PATH", missing)
    consumer = _SessionConsumer()
    # Act
    asyncio.run(broker_spawn.spawn_via_broker(consumer))
    # Assert
    return consumer


def test_broker_session_is_declined_without_a_base_image(declined_session):
    # Arrange
    consumer = declined_session
    # Act
    code = consumer.closed_with
    # Assert
    assert code == 4003


def test_declined_broker_session_tells_the_user(declined_session):
    # Arrange
    consumer = declined_session
    # Act
    shown = "".join(consumer.sent)
    # Assert
    assert execution.TERMINAL_UNAVAILABLE_MESSAGE in shown


def test_declined_broker_session_never_contacts_the_broker(declined_session):
    # Arrange
    consumer = declined_session
    # Act
    client = consumer.broker_client
    # Assert
    assert client is None
