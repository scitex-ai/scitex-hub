"""The AI pane's system text has exactly one sentence on the project's image.

The image its SciTeX tools run on (pinned, current or the user's own); a
project whose recorded version is no longer kept is told that its tools
cannot run, and why (operator ruling 2026-12-22: no fallback image). A real user and project in the test database, real
project and kept-version folders under tmp_path; the shared image comes from
the pytest-django ``settings`` fixture.
"""

from __future__ import annotations

import uuid

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User

from apps.infra.llm_app.views.chat_prompt import _inject_project_root
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import record_environment

PASSWORD = "pw-1234567890"  # pragma: allowlist secret


pytestmark = pytest.mark.django_db

OLD = "sandbox-20261201_090000"
NEW = "sandbox-20261222_090000"
GONE = "sandbox-20250101_000000"
IMAGE_SENTENCE = "Apptainer image"


@pytest.fixture
def hub(settings, tmp_path):
    """Kept versions OLD and NEW, ``current-sandbox`` at NEW; yields tmp_path."""
    images = (tmp_path / "singularity").resolve()
    for name in (OLD, NEW):
        (images / name).mkdir(parents=True)
    (images / "current-sandbox").symlink_to(NEW)
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = "test-token"  # pragma: allowlist secret
    settings.GITEA_URL = f"file://{tmp_path / 'gitea'}"
    settings.SINGULARITY_IMAGE_PATH = str(images / "current-sandbox")
    settings.SCITEX_HUB_IMAGE_VERSIONS_DIR = ""
    return tmp_path


def _prompt(base, version: str | None, *, own_image: bool = False) -> str:
    """The system text for a new user's project recorded at *version*.

    ``None``: no record. *own_image*: the user has their own container.
    """
    username = f"env-{uuid.uuid4().hex[:10]}"
    user = User.objects.create_user(username, password=PASSWORD)
    if own_image:
        own = base / "mine" / f"{username}.sif"
        own.parent.mkdir(exist_ok=True)
        own.write_bytes(b"SIF")
        user.profile.apptainer_container_path = str(own)
        user.profile.save(update_fields=["apptainer_container_path"])
    Project.objects.create(name="study", slug="study", description="", owner=user)
    root = base / "data" / "users" / username / "proj" / "study"
    root.mkdir(parents=True, exist_ok=True)
    if version is not None:
        record_environment(
            root, image={"image": "x", "version": version, "scitex": "2.30.1"}
        )
    return async_to_sync(_inject_project_root)("Guide", user, "study")


def test_a_pinned_project_gets_one_image_sentence(hub):
    # Arrange
    version = OLD
    # Act
    prompt = _prompt(hub, version)
    # Assert
    assert prompt.count(IMAGE_SENTENCE) == 1


def test_a_project_on_the_current_image_gets_one_image_sentence(hub):
    # Arrange
    version = None
    # Act
    prompt = _prompt(hub, version)
    # Assert
    assert prompt.count(IMAGE_SENTENCE) == 1


def test_a_project_whose_version_is_gone_gets_one_image_sentence(hub):
    # Arrange
    version = GONE
    # Act
    prompt = _prompt(hub, version)
    # Assert
    assert prompt.count(IMAGE_SENTENCE) == 1


def test_a_project_on_the_user_s_own_image_gets_one_image_sentence(hub):
    # Arrange
    version = OLD
    # Act
    prompt = _prompt(hub, version, own_image=True)
    # Assert
    assert prompt.count(IMAGE_SENTENCE) == 1


def test_a_pinned_project_is_told_its_pinned_image(hub):
    # Arrange
    version = OLD
    # Act
    prompt = _prompt(hub, version)
    # Assert
    assert f"\nSciTeX tools of this project run on Apptainer image {OLD} (pinned)." in (
        prompt
    )


def test_a_project_whose_version_is_gone_is_told_its_tools_cannot_run(hub):
    # Arrange
    version = GONE
    # Act
    prompt = _prompt(hub, version)
    # Assert
    assert (
        f"\nSciTeX tools of this project cannot run: Apptainer image {GONE} is no longer kept"
        in prompt
    )
