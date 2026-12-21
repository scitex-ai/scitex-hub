"""The AI's changes to project files reach the project's open Files panes.

Operator, 2026-12-21: 「ai が何かしたときに feedback が欲しい…少なくとも file
tree と recent files のところが反応するように」. One mechanism for every app
(``project_app.services.file_changes``): an assistant step and an agent's
/api/v1/ write announce the files they changed, and the Files pane's
websocket (``RepoMonitorConsumer``) forwards them with ``actor``.

Real pieces only: a real project directory under a temporary ``BASE_DIR``,
real users, projects and API keys, the Hub's full middleware and URLconf, the
real consumer through channels' WebsocketCommunicator, and the in-memory
channel layer.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync, sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.test import Client, override_settings

from apps.infra.accounts_app.models.api_key import APIKey
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    ActionResult,
    AssistantAction,
)
from apps.infra.llm_app.assistant.step_runner import StepRun
from apps.infra.project_app.consumers.repo_monitor import RepoMonitorConsumer
from apps.infra.project_app.models import Project
from apps.infra.project_app.services import file_changes

IN_MEMORY = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}


@pytest.fixture
def base_dir():
    with tempfile.TemporaryDirectory() as tmp:
        with override_settings(BASE_DIR=Path(tmp), CHANNEL_LAYERS=IN_MEMORY):
            yield Path(tmp)


@pytest.fixture
def lab(base_dir, django_user_model):
    owner = django_user_model.objects.create_user(username="fc-owner", password="x")
    project = Project.objects.create(
        slug="lab", owner=owner, name="lab", visibility="private"
    )
    root = base_dir / "data" / "users" / "fc-owner" / "proj" / "lab"
    (root / "data").mkdir(parents=True)
    (root / "data" / "raw.csv").write_text("a,b\n")
    (root / "README.md").write_text("# lab\n")
    return {"owner": owner, "project": project, "root": root}


# -- the comparison ------------------------------------------------------------


def test_a_comparison_finds_created_modified_and_deleted_files(tmp_path):
    # Arrange
    (tmp_path / "keep.txt").write_text("same")
    (tmp_path / "edit.txt").write_text("old")
    (tmp_path / "gone.txt").write_text("bye")
    before = file_changes.snapshot(tmp_path)
    (tmp_path / "edit.txt").write_text("new text")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "made.md").write_text("hi")

    # Act
    changes = file_changes.changes_between(before, file_changes.snapshot(tmp_path))

    # Assert
    assert [(c.path, c.event) for c in changes] == [
        ("edit.txt", "modify"),
        ("gone.txt", "delete"),
        ("sub/made.md", "create"),
    ]


def test_vcs_metadata_and_tool_caches_are_not_compared(tmp_path):
    # Arrange
    for skipped in (".git", "node_modules", "__pycache__"):
        (tmp_path / skipped).mkdir()
        (tmp_path / skipped / "x").write_text("x")
    (tmp_path / "paper.tex").write_text("x")

    # Act
    files = file_changes.snapshot(tmp_path)

    # Assert
    assert sorted(files) == ["paper.tex"]


def test_a_tree_too_large_to_compare_is_not_snapshotted(tmp_path):
    # Arrange
    for i in range(4):
        (tmp_path / f"f{i}").write_text("x")

    # Act
    files = file_changes.snapshot(tmp_path, max_files=3)

    # Assert
    assert files is None


# -- the pane's websocket --------------------------------------------------------


async def _connected(user, project) -> WebsocketCommunicator:
    communicator = WebsocketCommunicator(
        RepoMonitorConsumer.as_asgi(),
        f"/ws/project/repo-monitor/?project_id={project.pk}",
    )
    communicator.scope["user"] = user
    connected, _ = await communicator.connect()
    assert connected
    return communicator


def _write_report(root: Path):
    def run(ctx, arguments):
        (root / "results").mkdir(exist_ok=True)
        (root / "results" / "article.md").write_text("# Article\n")
        (root / "README.md").write_text("# lab (updated)\n")
        os.remove(root / "data" / "raw.csv")
        return ActionResult({"ok": True})

    return AssistantAction(
        name="demo_articles_build", app="Demo", title="Build", description="", run=run
    )


@pytest.mark.django_db(transaction=True)
def test_an_assistant_step_s_file_changes_reach_the_open_files_pane(lab):
    # Arrange
    ctx = ActionContext(request=None, user=lab["owner"], project=lab["project"])
    step = StepRun(_write_report(lab["root"]), ctx, {})

    async def scenario():
        communicator = await _connected(lab["owner"], lab["project"])
        await sync_to_async(step.work, thread_sensitive=False)()
        received = [await communicator.receive_json_from(timeout=5) for _ in range(3)]
        await communicator.disconnect()
        return received

    # Act
    received = asyncio.run(scenario())

    # Assert
    assert [
        (m["type"], m["event"], m["path"], m["actor"], m["source"]) for m in received
    ] == [
        ("fs_event", "modify", "README.md", "agent", "assistant"),
        ("fs_event", "delete", "data/raw.csv", "agent", "assistant"),
        ("fs_event", "create", "results/article.md", "agent", "assistant"),
    ]


@pytest.mark.django_db(transaction=True)
def test_a_paused_pane_receives_no_announced_changes(lab):
    # Arrange
    ctx = ActionContext(request=None, user=lab["owner"], project=lab["project"])
    step = StepRun(_write_report(lab["root"]), ctx, {})

    async def scenario():
        communicator = await _connected(lab["owner"], lab["project"])
        await communicator.send_json_to({"type": "pause"})
        await asyncio.sleep(0.05)
        await sync_to_async(step.work, thread_sensitive=False)()
        nothing = await communicator.receive_nothing(timeout=0.5)
        await communicator.disconnect()
        return nothing

    # Act
    nothing = asyncio.run(scenario())

    # Assert
    assert nothing is True


@pytest.mark.django_db(transaction=True)
def test_another_project_s_pane_hears_nothing(lab, django_user_model):
    # Arrange
    other = Project.objects.create(
        slug="other", owner=lab["owner"], name="other", visibility="private"
    )
    (lab["root"].parent / "other").mkdir()
    ctx = ActionContext(request=None, user=lab["owner"], project=lab["project"])
    step = StepRun(_write_report(lab["root"]), ctx, {})

    async def scenario():
        communicator = await _connected(lab["owner"], other)
        await sync_to_async(step.work, thread_sensitive=False)()
        nothing = await communicator.receive_nothing(timeout=0.5)
        await communicator.disconnect()
        return nothing

    # Act
    nothing = asyncio.run(scenario())

    # Assert
    assert nothing is True


# -- an agent's API call -----------------------------------------------------------


def _listen(project) -> str:
    layer = get_channel_layer()
    channel = async_to_sync(layer.new_channel)()
    async_to_sync(layer.group_add)(file_changes.group_name(project.pk), channel)
    return channel


def _heard(channel) -> dict:
    layer = get_channel_layer()

    async def receive():
        return await asyncio.wait_for(layer.receive(channel), timeout=2)

    return async_to_sync(receive)()


@pytest.mark.django_db
def test_an_agent_s_api_write_is_announced_as_the_agent_s(lab):
    # Arrange
    _row, raw = APIKey.create_key(lab["owner"], "agent", scopes=["hub:files:write"])
    channel = _listen(lab["project"])

    # Act
    response = Client().post(
        "/api/v1/hub/files",
        json.dumps({"project": "fc-owner/lab", "path": "notes/todo.md", "content": "x"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    heard = _heard(channel)

    # Assert
    assert (response.status_code, heard["actor"], heard["source"], heard["changes"]) == (
        201,
        "agent",
        "api",
        [{"event": "modify", "path": "notes/todo.md"}],
    )


@pytest.mark.django_db
def test_a_refused_api_write_announces_nothing(lab, django_user_model):
    # Arrange
    stranger = django_user_model.objects.create_user(username="fc-out", password="x")
    _row, raw = APIKey.create_key(stranger, "agent", scopes=["hub:files:write"])
    channel = _listen(lab["project"])
    (lab["root"] / "README.md").write_text("touched now")

    # Act
    response = Client().post(
        "/api/v1/hub/files",
        json.dumps({"project": "fc-owner/lab", "path": "x.md", "content": "x"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-2",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )

    # Assert
    with pytest.raises((asyncio.TimeoutError, TimeoutError)):
        _heard(channel)
    assert response.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_the_recent_list_sent_on_connect_is_marked_as_a_listing(lab):
    # Arrange
    async def scenario():
        communicator = await _connected(lab["owner"], lab["project"])
        await communicator.send_json_to({"type": "configure", "filters": {}})
        messages = []
        # receive_nothing, not a timed-out receive: that cancels the consumer.
        while not await communicator.receive_nothing(timeout=1):
            messages.append(await communicator.receive_json_from())
        await communicator.disconnect()
        return messages

    # Act
    messages = asyncio.run(scenario())
    listed = {m["path"]: m.get("initial") for m in messages if m["type"] == "fs_event"}

    # Assert
    assert listed == {"README.md": True, "data/raw.csv": True}
