"""The first login downloads nothing that nobody asked for. Real bash, no network."""

from __future__ import annotations

import os
import subprocess

import pytest
from django.contrib.auth.models import User

from apps.workspace.console_app.views.terminal.ai_programs import (
    follow_setting,
    welcome,
)
from apps.workspace.console_app.views.terminal.dotfiles import create_dotfiles_repo
from apps.workspace.console_app.views.terminal.workspace import ensure_workspace_sync

SETTING = "SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS"
OWN = "\nalias mine='echo mine'  # caf\udce9, written by the person\n"


@pytest.fixture
def programs(tmp_path):
    """A PATH whose ``curl``, ``node`` and ``npm`` only write down their calls."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("curl", "node", "npm"):
        program = folder / name
        program.write_text(f'#!/bin/bash\necho "{name} $*" >> "{tmp_path}/calls"\n')
        program.chmod(0o755)
    return folder


def _login(programs, home):
    """What a first login in *home* calls to download or install something."""
    subprocess.run(
        ["/bin/bash", "-c", ". ~/.bashrc"],
        cwd=home,
        env={"HOME": str(home), "PATH": f"{programs}:/usr/bin:/bin"},
        capture_output=True,
        timeout=30,
        check=False,
    )
    calls = programs.parent / "calls"
    return calls.read_text() if calls.exists() else ""


@pytest.fixture
def home(db, tmp_path):
    """Makes a person's home ready, as every start of a terminal does."""
    User.objects.create_user("ann-of-the-terminal")

    def ready():
        folder = tmp_path / "home"
        ensure_workspace_sync(folder, "ann-of-the-terminal", "study")
        return folder

    return ready


@pytest.fixture
def old_home(home, settings):
    """A home made while the first login still installed them, with own lines."""
    setattr(settings, SETTING, True)
    folder = home()
    bashrc = folder / "proj/dotfiles/bashrc"
    with open(bashrc, "a", encoding="utf-8", errors="surrogateescape") as file:
        file.write(OWN)
    setattr(settings, SETTING, False)
    return folder


def test_the_setting_is_off_by_default(settings):
    # Arrange
    named = os.environ.get(SETTING)
    # Act
    on = getattr(settings, SETTING)
    # Assert
    assert named or on is False


def test_a_new_home_installs_nothing(home, programs):
    # Arrange
    folder = home()
    # Act
    calls = _login(programs, folder)
    # Assert
    assert calls == ""


def test_with_the_setting_the_first_login_installs(home, programs, settings):
    # Arrange
    setattr(settings, SETTING, True)
    folder = home()
    # Act
    calls = _login(programs, folder)
    # Assert
    assert "npm install -g @anthropic-ai/claude-code" in calls


def test_an_old_home_installs_nothing_once_it_is_made_ready(home, old_home, programs):
    # Arrange
    folder = home()
    # Act
    calls = _login(programs, folder)
    # Assert
    assert calls == ""


def test_an_old_home_changes_in_one_line_only(home, old_home):
    # Arrange
    bashrc = old_home / "proj/dotfiles/bashrc"
    before = bashrc.read_bytes().split(b"\n")
    # Act
    home()
    after = bashrc.read_bytes().split(b"\n")
    # Assert
    assert (
        len(after) == len(before),
        [line for old, line in zip(before, after) if old != line],
    ) == (
        True,
        [b"if false; then  # SciTeX installs no AI programs by itself any more"],
    )


def test_what_was_installed_stays(home, old_home):
    # Arrange
    installed = old_home / ".npm-global/bin/claude"
    installed.parent.mkdir(parents=True)
    installed.write_text("#!/bin/bash\n")
    (old_home / ".ai-cli-installed").write_text("")
    # Act
    home()
    # Assert
    assert (installed.exists(), (old_home / ".ai-cli-installed").exists()) == (
        True,
        True,
    )


def test_a_home_follows_the_setting_back(home, old_home, programs, settings):
    # Arrange
    home()
    setattr(settings, SETTING, True)
    folder = home()
    # Act
    calls = _login(programs, folder)
    # Assert
    assert "npm install -g" in calls


def test_a_step_the_person_took_out_does_not_come_back(home, old_home):
    # Arrange
    bashrc = old_home / "proj/dotfiles/bashrc"
    bashrc.write_text("# agents sync\n# Aliases\nexport MINE=1\n")
    # Act
    home()
    # Assert
    assert bashrc.read_text() == "# agents sync\n# Aliases\nexport MINE=1\n"


def test_a_person_who_replaced_the_link_is_covered_too(home, old_home, programs):
    # Arrange
    link = old_home / ".bashrc"
    text = link.read_bytes()
    link.unlink()
    link.write_bytes(text)
    folder = home()
    # Act
    calls = _login(programs, folder)
    # Assert
    assert calls == ""


def test_a_link_is_left_alone(tmp_path):
    # Arrange
    (tmp_path / "theirs").write_text(
        'if ! command -v claude && ! [ -f "$HOME/.ai-cli-installed" ]; then\nfi\n'
    )
    (tmp_path / "bashrc").symlink_to("theirs")
    # Act
    changed = follow_setting(tmp_path / "bashrc")
    # Assert
    assert changed is False


def test_the_file_says_how_to_install_one(tmp_path):
    # Arrange
    folder = tmp_path / "dotfiles"
    folder.mkdir()
    # Act
    create_dotfiles_repo(folder, "ann")
    # Assert
    assert "npm install -g" in (folder / "README.md").read_text()


@pytest.mark.parametrize("installs, told", [(False, False), (True, True)])
def test_the_welcome_tells_to_start_only_what_is_there(settings, installs, told):
    # Arrange
    setattr(settings, SETTING, installs)
    # Act
    text = welcome().decode()
    # Assert
    assert any(name in text for name in ("claude", "codex", "gemini")) is told
