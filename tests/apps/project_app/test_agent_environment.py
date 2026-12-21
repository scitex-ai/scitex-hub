"""A project records which shared Apptainer image it was created with.

Operator decision (2026-12-21): one shared image for every user; each project
holds only a settings file, and that file says which image version the
project was made with. Real files under tmp_path stand in for the sandbox.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.services.agent_environment import (
    current_image,
    environment_note,
    record_environment,
    recorded_image,
)

PASSWORD = "pw-1234567890"  # pragma: allowlist secret
IMAGE = {
    "image": "/app/singularity/current-sandbox",
    "version": "sandbox-20261221_101500",
    "scitex": "2.30.1",
}


@pytest.fixture
def sandbox_link(tmp_path) -> Path:
    sandbox = tmp_path / "singularity" / "sandbox-20261221_101500"
    dist_info = (
        sandbox / "usr/local/lib/python3.11/site-packages/scitex-2.30.1.dist-info"
    )
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex\nVersion: 2.30.1\nSummary: x\n"
    )
    link = tmp_path / "singularity" / "current-sandbox"
    link.symlink_to(sandbox.name)
    return link


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, timeout=10
    )


def _origin(path: Path) -> Path:
    """A real repository standing where the project's Gitea repository would be."""
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Origin")
    _git(path, "config", "user.email", "origin@example.invalid")
    (path / "README.md").write_text("Gitea initial README\n")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "Initial commit")
    return path


@pytest.fixture
def clone_settings(settings, tmp_path, sandbox_link):
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""  # pragma: allowlist secret
    settings.GITEA_URL = f"file://{tmp_path / 'gitea'}"
    settings.SINGULARITY_IMAGE_PATH = str(sandbox_link)
    return settings


def _project(username: str, slug: str) -> Project:
    user = User.objects.create_user(username, password=PASSWORD)
    return Project.objects.create(name=slug, slug=slug, description="", owner=user)


def _read(project_path: Path) -> dict:
    return yaml.safe_load((project_path / ".scitex/agent/tools.yaml").read_text())


def test_current_image_resolves_version_and_scitex(sandbox_link):
    # Arrange
    expected = {
        "image": str(sandbox_link),
        "version": "sandbox-20261221_101500",
        "scitex": "2.30.1",
    }
    # Act
    info = current_image(path=sandbox_link)
    # Assert
    assert info == expected


def test_missing_image_gives_empty_values(tmp_path):
    # Arrange
    missing = tmp_path / "no-such-sandbox"
    # Act
    info = current_image(path=missing)
    # Assert
    assert info == {"image": str(missing), "version": "", "scitex": ""}


def test_sif_image_version_is_its_file_name(tmp_path):
    # Arrange
    sif = tmp_path / "scitex-20261221.sif"
    sif.write_bytes(b"")
    # Act
    info = current_image(path=sif)
    # Assert
    assert info == {"image": str(sif), "version": "scitex-20261221", "scitex": ""}


def test_record_environment_writes_the_container_block(tmp_path):
    # Arrange
    project = tmp_path / "study"
    project.mkdir()
    # Act
    record_environment(project, image=IMAGE)
    container = _read(project)["container"]
    # Assert
    assert (
        container["image"],
        container["version"],
        container["scitex"],
        container["recorded_at"].endswith("+00:00"),
    ) == (IMAGE["image"], IMAGE["version"], IMAGE["scitex"], True)


def test_second_record_keeps_the_creation_snapshot(tmp_path):
    # Arrange
    project = tmp_path / "study"
    project.mkdir()
    record_environment(project, image=IMAGE)
    first = _read(project)["container"]
    newer = {**IMAGE, "version": "sandbox-20270101_000000", "scitex": "2.31.0"}
    # Act
    record_environment(project, image=newer)
    # Assert
    assert _read(project)["container"] == first


def test_other_top_level_keys_survive(tmp_path):
    # Arrange
    project = tmp_path / "study"
    record_file = project / ".scitex/agent/tools.yaml"
    record_file.parent.mkdir(parents=True)
    record_file.write_text(
        yaml.safe_dump({"tools": ["plt", "stats"], "skills": ["writer"]})
    )
    # Act
    record_environment(project, image=IMAGE)
    data = _read(project)
    # Assert
    assert (data["tools"], data["skills"], data["container"]["version"]) == (
        ["plt", "stats"],
        ["writer"],
        IMAGE["version"],
    )


@pytest.mark.django_db
def test_creating_a_project_records_the_image(client, settings, tmp_path, sandbox_link):
    # Arrange
    settings.BASE_DIR = tmp_path
    settings.GITEA_TOKEN = ""  # pragma: allowlist secret
    settings.SINGULARITY_IMAGE_PATH = str(sandbox_link)
    user = User.objects.create_user("env-creator", password=PASSWORD)
    client.force_login(user)
    # Act
    client.post(
        "/new/",
        {
            "name": "env-made",
            "description": "",
            "init_type": "empty",
            "project_type": "local",
            "visibility": "private",
        },
    )
    project = Project.objects.get(owner=user, name="env-made")
    root = tmp_path / "data" / "users" / user.username / "proj" / project.slug
    container = _read(root)["container"]
    # Assert
    assert (container["version"], container["scitex"]) == (
        "sandbox-20261221_101500",
        "2.30.1",
    )


@pytest.mark.django_db
def test_post_save_clone_records_the_image(clone_settings, tmp_path):
    # Arrange
    from apps.infra.project_app.signals.project_initialization import (
        _clone_gitea_repo_to_data_dir,
    )

    project = _project("env-signal", "env-signal-made")
    _origin(tmp_path / "gitea" / "env-signal" / "env-signal-made.git")
    root = tmp_path / "data" / "users" / "env-signal" / "proj" / "env-signal-made"
    # Act
    _clone_gitea_repo_to_data_dir(project)
    # Assert
    assert _read(root)["container"]["version"] == "sandbox-20261221_101500"


@pytest.mark.django_db
def test_post_save_clone_leaves_a_template_clone_untouched(clone_settings, tmp_path):
    # Arrange
    from apps.infra.project_app.signals.project_initialization import (
        _clone_gitea_repo_to_data_dir,
    )

    project = _project("env-tmpl", "env-tmpl-made")
    project._template_scaffold_pending = True
    _origin(tmp_path / "gitea" / "env-tmpl" / "env-tmpl-made.git")
    root = tmp_path / "data" / "users" / "env-tmpl" / "proj" / "env-tmpl-made"
    # Act
    _clone_gitea_repo_to_data_dir(project)
    # Assert
    assert ((root / ".git").is_dir(), (root / ".scitex").exists()) == (True, False)


@pytest.mark.django_db
def test_clone_gitea_to_local_records_the_image(clone_settings, tmp_path):
    # Arrange
    project = _project("env-local", "env-local-made")
    project.git_url = str(_origin(tmp_path / "origin" / "env-local-made"))
    # Act
    ok, path = project.clone_gitea_to_local()
    # Assert
    assert (ok, _read(Path(path))["container"]["scitex"]) == (True, "2.30.1")


NOW_SAME = {"image": IMAGE["image"], "version": IMAGE["version"], "scitex": "2.30.1"}
NOW_NEWER = {
    "image": IMAGE["image"],
    "version": "sandbox-20270105_090000",
    "scitex": "2.31.0",
}


def _recorded_project(tmp_path: Path, image: dict) -> Path:
    project = tmp_path / "study"
    project.mkdir()
    record_environment(project, image=image)
    return project


def test_environment_note_for_the_current_image(tmp_path):
    # Arrange
    project = _recorded_project(tmp_path, IMAGE)
    # Act
    note = environment_note(project, now=NOW_SAME)
    # Assert
    assert note == (
        "Project environment: shared Apptainer image "
        "sandbox-20261221_101500 (scitex 2.30.1), the current one."
    )


def test_environment_note_for_a_newer_shared_image(tmp_path):
    # Arrange
    project = _recorded_project(tmp_path, IMAGE)
    # Act
    note = environment_note(project, now=NOW_NEWER)
    # Assert
    assert note == (
        "Project environment: this project was made with Apptainer image "
        "sandbox-20261221_101500 (scitex 2.30.1); the shared image is now "
        "sandbox-20270105_090000 (scitex 2.31.0). Mention this if the user's "
        "results may depend on versions."
    )


def test_environment_note_without_a_record_is_empty(tmp_path):
    # Arrange
    project = tmp_path / "study"
    project.mkdir()
    # Act
    note = environment_note(project, now=NOW_NEWER)
    # Assert
    assert note == ""


def test_environment_note_leaves_out_an_empty_scitex(tmp_path):
    # Arrange
    project = _recorded_project(tmp_path, {**IMAGE, "scitex": ""})
    # Act
    note = environment_note(project, now={**NOW_NEWER, "scitex": ""})
    # Assert
    assert note == (
        "Project environment: this project was made with Apptainer image "
        "sandbox-20261221_101500; the shared image is now "
        "sandbox-20270105_090000. Mention this if the user's results may "
        "depend on versions."
    )


def test_environment_note_for_an_unreadable_record_is_empty(tmp_path):
    # Arrange
    project = tmp_path / "study"
    record_file = project / ".scitex/agent/tools.yaml"
    record_file.parent.mkdir(parents=True)
    record_file.write_text("container: [not: closed\n")
    # Act
    note = environment_note(project, now=NOW_SAME)
    # Assert
    assert note == ""


def test_recorded_image_reads_a_json_record(tmp_path):
    # Arrange
    project = tmp_path / "study"
    record_file = project / ".scitex/agent/tools.json"
    record_file.parent.mkdir(parents=True)
    record_file.write_text('{"container": {"version": "sandbox-1", "scitex": "2.0"}}')
    # Act
    record = recorded_image(project)
    # Assert
    assert record == {"version": "sandbox-1", "scitex": "2.0"}


def test_recorded_image_without_a_container_block_is_none(tmp_path):
    # Arrange
    project = tmp_path / "study"
    record_file = project / ".scitex/agent/tools.yaml"
    record_file.parent.mkdir(parents=True)
    record_file.write_text("tools:\n- plt\n")
    # Act
    record = recorded_image(project)
    # Assert
    assert record is None
