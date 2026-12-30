"""The ssh a remote terminal runs on this server connects, and nothing else.

ssh itself is asked (``ssh -G``) what it makes of our options, so an option it
does not know, or a later one that wins, is seen.
"""

import shutil
import subprocess

import pytest

from apps.infra.project_app.ssh_safety import ssh_login_argv, ssh_probe_argv

pytestmark = [
    pytest.mark.security,
    pytest.mark.skipif(not shutil.which("ssh"), reason="needs the ssh program"),
]

HOST_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
WANTED = {
    "escapechar": "none",
    "permitlocalcommand": "no",
    "clearallforwardings": "yes",
    "forwardagent": "no",
    "forwardx11": "no",
    "tunnel": "false",
    "controlmaster": "false",
    "identityagent": "none",
    "identitiesonly": "yes",
}


def _understood(build) -> dict:
    argv = build(
        ssh_port=22,
        ssh_key="/k",
        ssh_user="alice",
        ssh_host="example.com",
        host_key=HOST_KEY,
        remote_command="exec bash -l",
    )
    out = subprocess.run(
        [argv[0], "-G", *argv[1:]], capture_output=True, text=True, check=True
    )
    return dict(ln.split(" ", 1) for ln in out.stdout.splitlines() if " " in ln)


@pytest.fixture(autouse=True)
def _no_lookup(settings):
    # The name is not looked up: these tests ask ssh, not the network.
    settings.SCITEX_HUB_SSH_INTERNAL_HOSTS = ("example.com",)


@pytest.mark.parametrize("build", [ssh_login_argv, ssh_probe_argv])
def test_nothing_leads_from_the_connection_to_this_server(build):
    # Arrange
    names = WANTED
    # Act
    options = _understood(build)
    # Assert
    assert {name: options.get(name) for name in names} == WANTED


@pytest.mark.parametrize("build", [ssh_login_argv, ssh_probe_argv])
@pytest.mark.parametrize(
    "name", ["proxycommand", "proxyjump", "controlpath", "localcommand",
             "localforward", "remoteforward", "dynamicforward"]
)  # fmt: skip
def test_no_way_around_is_set(build, name):
    # Arrange
    # Act
    options = _understood(build)
    # Assert
    assert options.get(name, "none") == "none"
