"""The console's own switch, and whose account a program may have.

The real broker, allocation, pages and settings files; settings are changed as
a server's settings would be. That nothing is started is looked at where a
program would be started.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.infra.workspace_app.services import environment
from apps.workspace.console_app.services import console_switch
from apps.workspace.console_app.services.terminal_broker.allocation import (
    Allocation,
    AllocationState,
)
from apps.workspace.console_app.services.terminal_broker.broker import (
    STARTING_ACTIONS,
    TerminalBroker,
)
from apps.workspace.console_app.services.terminal_broker.session import TerminalSession
from apps.workspace.console_app.views.terminal import (
    broker_spawn,
    remote_spawn,
    trip_spawn,
)

ROOT = Path(__file__).resolve().parents[4]
SENTENCE = "Terminal is not available on this server yet."


SWITCHES = ["SCITEX_HUB_CONSOLE_ENABLED", "SCITEX_HUB_REMOTE_TERMINALS_ENABLED"]


def _setting(module: str, value: str | None, name: str) -> str:
    """The switch as a settings file gives it, in a process of its own."""
    env = {k: v for k, v in os.environ.items() if k != name}
    if value is not None:
        env[name] = value
    code = f"import {module} as s; print('SWITCH', s.{name})"
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True
    )
    return out.stdout.split("SWITCH", 1)[-1].strip() or out.stderr[-500:]


@pytest.fixture
def switched_off(settings):
    settings.SCITEX_HUB_CONSOLE_ENABLED = False
    return settings


@pytest.fixture
def folders(settings, tmp_path):
    """alice's folder on this server; ``folders("bob")`` adds bob's."""
    settings.USER_DATA_ROOT = str(tmp_path / "data" / "users")
    settings.ORG_DATA_ROOT = str(tmp_path / "data" / "organizations")

    def add(name, root="users"):
        (tmp_path / "data" / root / name / "proj").mkdir(parents=True)
        return tmp_path / "data" / root

    add("alice")
    return add


# --- the setting -----------------------------------------------------------


@pytest.mark.parametrize("name", SWITCHES)
@pytest.mark.parametrize("value", [None, "", "false", "0", "no", "off", "maybe"])
def test_a_server_offers_no_console_unless_told_to(value, name):
    # Arrange
    module = "config.settings.settings_projects"
    # Act
    switch = _setting(module, value, name)
    # Assert
    assert switch == "False"


@pytest.mark.parametrize("name", SWITCHES)
def test_a_server_offers_the_console_when_told_to(name):
    # Arrange
    module = "config.settings.settings_projects"
    # Act
    switch = _setting(module, "true", name)
    # Assert
    assert switch == "True"


def test_development_has_the_console_on(settings):
    # Arrange
    # Act
    on = console_switch.console_enabled()
    # Assert
    assert on


@pytest.mark.parametrize("value", [None, "true", 1, "False"])
def test_only_a_plain_true_switches_it_on(settings, value):
    # Arrange
    settings.SCITEX_HUB_CONSOLE_ENABLED = value
    # Act
    on = console_switch.console_enabled()
    # Assert
    assert not on


# --- the broker obeys ------------------------------------------------------


@pytest.mark.parametrize("action", sorted(STARTING_ACTIONS))
def test_the_broker_starts_nothing_when_it_is_off(switched_off, tmp_path, action):
    # Arrange
    broker = TerminalBroker(str(tmp_path / "b.sock"))
    message = {"action": action, "username": "alice", "project_slug": "p"}
    # Act
    answer = broker._handle_message(message, None)
    # Assert
    assert (answer, broker.allocations, broker.sessions) == (
        {"status": "error", "error": SENTENCE},
        {},
        {},
    )


def test_the_broker_still_answers_and_stops_when_it_is_off(switched_off, tmp_path):
    # Arrange
    broker = TerminalBroker(str(tmp_path / "b.sock"))
    # Act
    answer = broker._handle_message({"action": "env_status", "username": "alice"}, None)
    # Assert
    assert answer["status"] == "ok"


def _allocation() -> Allocation:
    return Allocation(
        username="alice",
        project_slug="p",
        container_path="/images/one.sif",
        host_user_dir=Path("/data/users/alice"),
        host_project_dir=Path("/data/users/alice/proj/p"),
    )


@pytest.mark.parametrize("begin", ["start", "attach"])
def test_an_allocation_is_refused_when_it_is_off(switched_off, begin):
    # Arrange: as an automatic restart would, without asking the broker.
    alloc = _allocation()
    # Act
    ok = alloc.start() if begin == "start" else alloc.attach_to_existing("7")
    # Assert
    assert (ok, alloc.state, "switched off" in alloc.last_error, alloc._sbatch_sent) == (
        False,
        AllocationState.DEAD,
        True,
        False,
    )


def test_a_terminal_of_its_own_job_is_refused_when_it_is_off(switched_off, tmp_path):
    # Arrange
    session = TerminalSession("s1", "alice", tmp_path, tmp_path, "/images/one.sif", "p")
    # Act
    ok = session.spawn()
    # Assert
    assert (ok, session.pid, session.last_error) == (False, None, SENTENCE)


# --- the pages obey, whatever images are there -----------------------------


class _Consumer:
    """What a terminal page's connection is asked to do, recorded."""

    def __init__(self):
        self.sent, self.code = [], None
        self.user = SimpleNamespace(username="alice", is_authenticated=True)
        self.project = SimpleNamespace(
            owner=self.user, slug="p", name="p", project_type="local"
        )
        self.screen_session, self.provider = "scitex-0", "anthropic-oauth"

    def _setup_ai_configs(self, *args):
        pass

    async def send(self, text_data):
        self.sent.append(text_data)

    async def close(self, code=None):
        self.code = code


@pytest.fixture
def an_image(settings, tmp_path, folders):
    image = tmp_path / "current-sandbox"
    image.mkdir()
    settings.SINGULARITY_IMAGE_PATH = str(image)
    # A file a person can put into the own project never offers a terminal.
    (tmp_path / "data/users/alice/proj/p/.singularity/custom.sif").mkdir(parents=True)
    return image


@pytest.mark.parametrize("way", ["spawn_via_broker", "spawn_direct"])
def test_a_terminal_page_is_declined_although_an_image_is_there(
    switched_off, an_image, way
):
    # Arrange
    consumer = _Consumer()
    # Act
    asyncio.run(getattr(broker_spawn, way)(consumer))
    # Assert
    assert (consumer.code, SENTENCE in "".join(consumer.sent)) == (4003, True)


def test_a_declined_page_makes_no_folder(switched_off, an_image, tmp_path):
    # Arrange
    before = sorted(tmp_path.rglob("*"))
    # Act
    asyncio.run(broker_spawn.spawn_via_broker(_Consumer()))
    # Assert
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    "spawn", [remote_spawn.spawn_remote_ssh, trip_spawn.spawn_trip_ssh]
)
def test_a_remote_terminal_is_declined_when_its_switch_is_off(settings, spawn):
    # Arrange: the console itself is on; the project has no connection to look at.
    settings.SCITEX_HUB_REMOTE_TERMINALS_ENABLED = False
    consumer = _Consumer()
    # Act
    asyncio.run(spawn(consumer))
    # Assert
    assert (consumer.code, SENTENCE in "".join(consumer.sent)) == (4003, True)


@pytest.mark.parametrize(
    "spawn", [remote_spawn.spawn_remote_ssh, trip_spawn.spawn_trip_ssh]
)
def test_a_remote_terminal_goes_on_when_only_the_console_is_off(switched_off, spawn):
    # Arrange
    consumer = _Consumer()
    # Act
    asyncio.run(spawn(consumer))
    # Assert: it got as far as the missing connection.
    assert "onfiguration not found" in "".join(consumer.sent)


@pytest.mark.django_db
def test_the_workspace_page_says_that_the_server_offers_none(
    switched_off, an_image, django_user_model
):
    # Arrange
    from apps.infra.project_app.models import Project

    user = django_user_model.objects.create_user("alice", "a@qa.scitex.invalid", "x")
    project = Project.objects.create(name="p", slug="p", owner=user)
    # Act
    # Assert
    with pytest.raises(environment.EnvironmentUnavailable, match="switched off"):
        environment.start_message(user, project)


def _app_answer(tmp_path) -> str:
    """What the author of an app reads while no Workspace runs."""
    from apps.workspace.apps_app.services import dev_app_runner

    (tmp_path / "data/users/alice/proj/app").mkdir(parents=True)
    (tmp_path / "data/users/alice/proj/app/manifest.json").write_text("{}")
    (tmp_path / "data/users/alice/proj/app/views.py").write_text("")
    app = SimpleNamespace(source_owner="alice", source_repo="app", module_name="app")
    try:
        dev_app_runner.run_dev_context(app, "alice", None, "")
    except dev_app_runner.WorkspaceNotRunning as exc:
        return str(exc)
    return "it ran"


@pytest.mark.parametrize(
    ("on", "words"), [(False, "does not offer SciTeX Workspaces"), (True, "Start your")]
)
def test_an_app_sends_nobody_to_a_workspace_the_server_does_not_offer(
    settings, folders, tmp_path, fake_slurm, on, words
):
    # Arrange
    settings.SCITEX_HUB_CONSOLE_ENABLED = on
    settings.BASE_DIR = tmp_path
    # Act
    answer = _app_answer(tmp_path)
    # Assert
    assert words in answer


# --- whose account ---------------------------------------------------------


@pytest.mark.parametrize("root", ["users", "organizations"])
def test_the_hubs_account_is_refused_beside_other_peoples_folders(folders, root):
    # Arrange
    folders("bob", root)
    # Act
    # Assert
    with pytest.raises(console_switch.ConsoleOff, match="Hub's own account"):
        console_switch.require_own_account("alice", own=False)


def test_the_persons_own_account_is_allowed_beside_other_peoples_folders(folders):
    # Arrange
    folders("bob")
    # Act
    refused = console_switch.require_own_account("alice", own=True)
    # Assert
    assert refused is None


def test_a_server_of_one_person_may_use_its_own_account(folders):
    # Arrange: somebody runs the Hub alone, for oneself.
    # Act
    refused = console_switch.require_own_account("alice", own=False)
    # Assert
    assert refused is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root can list every folder")
def test_folders_that_cannot_be_listed_count_as_other_peoples(folders, tmp_path):
    # Arrange
    root = tmp_path / "data" / "users"
    root.chmod(0o300)
    # Act
    # Assert
    try:
        with pytest.raises(console_switch.ConsoleOff):
            console_switch.require_own_account("alice", own=False)
    finally:
        root.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="a root broker uses the person's account")
def test_a_broker_that_is_not_root_starts_nothing_beside_other_peoples_folders(folders):
    # Arrange: the console is on; the broker could only submit as itself.
    folders("bob")
    alloc = _allocation()
    # Act
    ok = alloc.start()
    # Assert
    assert (ok, "Hub's own account" in alloc.last_error, alloc._sbatch_sent) == (
        False,
        True,
        False,
    )


def test_a_terminal_of_its_own_job_is_refused_beside_other_peoples_folders(
    folders, tmp_path
):
    # Arrange: such a job always has the broker's account.
    folders("bob")
    session = TerminalSession("s1", "alice", tmp_path, tmp_path, "/images/one.sif", "p")
    # Act
    ok = session.spawn()
    # Assert
    assert (ok, session.pid) == (False, None)
