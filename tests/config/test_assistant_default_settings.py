"""What the documentation says about the default AI destination can be set."""

import os
import subprocess
import sys

import pytest

SHOW = "from config.settings import settings_chat as s; print('VALUE', s.{name})"


@pytest.mark.parametrize(
    "name, value, read",
    [
        ("SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE", "public", "public"),
        ("SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE", None, ""),
        ("SCITEX_HUB_ASSISTANT_DEFAULT_LABEL", "Our AI", "Our AI"),
        ("SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS", "true", "True"),
        ("SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED", "true", "True"),
        ("SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED", None, "False"),
        ("SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS", None, "16384"),
    ],
)
def test_the_default_destinations_settings_come_from_the_environment(
    name, value, read
):
    # Arrange: a fresh process, since settings are read once at import.
    env = {key: text for key, text in os.environ.items() if key != name}
    if value is not None:
        env[name] = value
    # Act
    done = subprocess.run(
        [sys.executable, "-c", SHOW.format(name=name)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    # Assert
    # (the settings print a notice of their own before it)
    assert done.stdout.splitlines()[-1].strip() == f"VALUE {read}".strip()
