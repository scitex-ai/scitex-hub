"""The AI pane's system text says which shared image the project was made with.

A real user and project in the test database, a real project directory and a
real sandbox under tmp_path; the shared image comes from the pytest-django
``settings`` fixture.
"""

from __future__ import annotations

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User

from apps.infra.llm_app.views.chat_prompt import _inject_project_root
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import record_environment

PASSWORD = "pw-1234567890"  # pragma: allowlist secret


@pytest.mark.django_db
def test_prompt_carries_the_project_environment_note(settings, tmp_path):
    # Arrange
    sandbox = tmp_path / "singularity" / "sandbox-20270105_090000"
    sandbox.mkdir(parents=True)
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = "test-token"  # pragma: allowlist secret
    settings.GITEA_URL = f"file://{tmp_path / 'gitea'}"
    settings.SINGULARITY_IMAGE_PATH = str(sandbox)
    user = User.objects.create_user("env-pane", password=PASSWORD)
    Project.objects.create(
        name="env-pane-study", slug="env-pane-study", description="", owner=user
    )
    root = tmp_path / "data" / "users" / "env-pane" / "proj" / "env-pane-study"
    root.mkdir(parents=True, exist_ok=True)
    record_environment(
        root,
        image={
            "image": str(sandbox),
            "version": "sandbox-20261221_101500",
            "scitex": "2.30.1",
        },
    )
    # Act
    prompt = async_to_sync(_inject_project_root)("Guide", user, "env-pane-study")
    # Assert
    assert (
        "\nProject environment: this project was made with Apptainer image "
        "sandbox-20261221_101500 (scitex 2.30.1); the shared image is now "
        "sandbox-20270105_090000." in prompt
    )
