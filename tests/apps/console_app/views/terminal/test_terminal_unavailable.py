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
