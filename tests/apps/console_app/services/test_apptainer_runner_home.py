"""The local ``apptainer exec`` gives its process a writable HOME.

WHY THIS TEST EXISTS. Measured with apptainer 1.5.5 and the sac-base image:
under ``--contain --cleanenv --no-home`` the process got
``HOME=/home/<host user>``, a path that does not exist on a read-only
root, so ``mkdir $HOME/.scitex`` failed ("Read-only file system") and
apptainer warned "Error changing the container working directory. Using
'/' instead". scitex config and logs, matplotlib, fontconfig and TeX
caches all write under ``~``. ``--env HOME=...`` does not help: apptainer
refuses it ("Overriding HOME environment variable with APPTAINERENV_HOME
is not permitted"); ``--home`` with ``--no-home`` sets HOME and binds
nothing.

No mocks: the command builder is a pure function of its arguments.
"""

from __future__ import annotations

from pathlib import Path

from apps.workspace.console_app.services.apptainer_runner import (
    LOCAL_PROJECT_ROOT,
    build_apptainer_exec_cmd,
)

_INNER = ["python", "-c", "print(1)"]
_PROJECT = Path("/srv/data/users/owner/proj/lab")
_IMAGE = "/opt/images/base.sif"


def _cmd(env_vars=None) -> list[str]:
    return build_apptainer_exec_cmd(
        _INNER, _PROJECT, env_vars=env_vars, container_path=_IMAGE
    )


def _options(cmd: list[str]) -> list[str]:
    """The apptainer options: everything before the image separator."""
    return cmd[: cmd.index("--")]


def test_home_is_under_the_container_s_private_tmp():
    # Arrange
    cmd = _cmd()
    # Act
    home = cmd[cmd.index("--home") + 1]
    # Assert
    assert home == "/tmp" or home.startswith("/tmp/")


def test_the_host_home_is_still_not_mounted():
    # Arrange
    cmd = _cmd()
    # Act
    options = set(_options(cmd))
    # Assert
    assert {"--contain", "--cleanenv", "--no-home"} <= options


def test_home_is_not_passed_as_an_env_var_apptainer_refuses():
    # Arrange
    cmd = _cmd()
    # Act
    env_args = [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--env"]
    # Assert
    assert not any(arg.startswith("HOME=") for arg in env_args)


def test_a_caller_s_home_wins():
    # Arrange
    env_vars = {"HOME": "/workspace/.home"}
    # Act
    cmd = _cmd(env_vars)
    # Assert
    assert cmd[cmd.index("--home") + 1] == "/workspace/.home"


def test_a_caller_s_home_is_set_once():
    # Arrange
    env_vars = {"HOME": "/workspace/.home"}
    # Act
    cmd = _cmd(env_vars)
    # Assert
    assert cmd.count("--home") == 1


def test_a_caller_s_home_is_not_also_an_env_var():
    # Arrange
    env_vars = {"HOME": "/workspace/.home", "DEBUG": "1"}
    # Act
    cmd = _cmd(env_vars)
    # Assert
    assert [cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--env"] == ["DEBUG=1"]


def test_the_caller_s_env_vars_are_left_unchanged():
    # Arrange
    env_vars = {"HOME": "/workspace/.home"}
    # Act
    _cmd(env_vars)
    # Assert
    assert env_vars == {"HOME": "/workspace/.home"}


def test_the_working_directory_is_the_project():
    # Arrange
    cmd = _cmd()
    # Act
    pwd = cmd[cmd.index("--pwd") + 1]
    # Assert
    assert pwd == LOCAL_PROJECT_ROOT


def test_the_inner_command_still_follows_the_image():
    # Arrange
    cmd = _cmd()
    # Act
    tail = cmd[cmd.index("--") :]
    # Assert
    assert tail == ["--", _IMAGE, *_INNER]
