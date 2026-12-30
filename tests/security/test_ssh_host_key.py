#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A person's computer is recognised by its key before anything is sent to it.

A real SSH server in this process plays the computer. It writes down every
sign-in that is tried, and it can change its key. One assertion per test
(STX-TQ007).
"""

from __future__ import annotations

import socket
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import paramiko
import pytest

from apps.infra.project_app.models import RemoteCredential
from apps.infra.project_app.services.failed_answer import (
    ssh_did_not_work,
    ssh_key_changed,
    ssh_key_needed,
)
from apps.infra.project_app.ssh_connect import connect_ssh
from apps.infra.project_app.ssh_host_key import (
    fingerprint,
    key_options,
    read_host_key,
    ssh_failed,
)
from apps.infra.project_app.ssh_safety import (
    HostNotReached,
    minimal_ssh_env,
    ssh_probe_argv,
)

pytestmark = pytest.mark.security

HOST = "127.0.0.1"
PAGE = "/accounts/settings/remote/"


class _Door(paramiko.ServerInterface):
    """Lets the person's key in and notes who knocked."""

    def __init__(self, tried):
        self.tried = tried

    def get_allowed_auths(self, username):
        return "publickey,password"

    def check_auth_publickey(self, username, key):
        self.tried.append("key")
        return paramiko.AUTH_SUCCESSFUL

    def check_auth_password(self, username, password):
        self.tried.append("password")
        return paramiko.AUTH_FAILED


class _Computer:
    """An SSH server on this machine; ``key`` can be exchanged."""

    def __init__(self):
        self.key, self.tried = paramiko.ECDSAKey.generate(), []
        self.listener = socket.create_server((HOST, 0))
        self.port = self.listener.getsockname()[1]
        self.open, self.wires = True, []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while self.open:
            try:
                wire, _address = self.listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(wire)
            transport.add_server_key(self.key)
            self.wires.append(transport)
            try:
                transport.start_server(
                    server=_Door(self.tried), event=threading.Event()
                )
            except paramiko.SSHException:
                continue

    def shows(self) -> str:
        return f"{self.key.get_name()} {self.key.get_base64()}"

    def close(self):
        self.open = False
        self.listener.close()
        for transport in self.wires:
            transport.close()


@pytest.fixture
def computer(settings):
    """The person's computer; the operator allows this machine and its port."""
    one = _Computer()
    settings.SCITEX_HUB_SSH_INTERNAL_HOSTS = [HOST]
    settings.SCITEX_HUB_SSH_PORTS = [one.port]
    yield one
    one.close()


@pytest.fixture
def private_key(tmp_path):
    path = tmp_path / "id_test"
    paramiko.ECDSAKey.generate().write_private_key_file(str(path))
    path.chmod(0o600)
    return str(path)


def _credential(computer, private_key, host_key):
    return SimpleNamespace(
        ssh_host=HOST,
        ssh_port=computer.port,
        ssh_username="me",
        private_key_path=private_key,
        host_key=host_key,
    )


def _refusal(credential) -> list:
    """What the person is told when the connection is refused."""
    try:
        connect_ssh(credential, timeout=5).close()
    except HostNotReached as refused:
        return refused.messages
    return ["CONNECTED"]


# -- the key itself ------------------------------------------------------------


def test_the_key_is_read_without_a_sign_in(computer):
    # Arrange
    shown = computer.shows()
    # Act
    key = read_host_key(HOST, computer.port)
    # Assert
    assert (key, computer.tried) == (shown, [])


def test_the_fingerprint_is_the_one_ssh_keygen_prints(computer, tmp_path):
    # Arrange
    file = tmp_path / "host.pub"
    file.write_text(computer.shows() + "\n")
    printed = subprocess.run(
        ["ssh-keygen", "-l", "-f", str(file)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Act
    own = fingerprint(computer.shows())
    # Assert
    assert printed.split()[1] == own


def test_a_host_that_does_not_answer_gets_the_usual_sentence(settings):
    # Arrange
    settings.SCITEX_HUB_SSH_INTERNAL_HOSTS = [HOST]
    settings.SCITEX_HUB_SSH_PORTS = [1]
    # Act
    refused = pytest.raises(HostNotReached)
    # Assert
    with refused:
        read_host_key(HOST, 1, timeout=2)


# -- paramiko --------------------------------------------------------------------


def test_the_known_computer_is_reached(computer, private_key):
    # Arrange
    credential = _credential(computer, private_key, computer.shows())
    # Act
    answer = _refusal(credential)
    # Assert
    assert answer == ["CONNECTED"]


@pytest.mark.parametrize("known", ["", "nonsense", "ssh-ed25519 a b"])
def test_an_unknown_computer_is_not_signed_in_to(computer, private_key, known):
    # Arrange
    credential = _credential(computer, private_key, known)
    # Act
    answer = _refusal(credential)
    # Assert
    assert (answer, computer.tried) == ([ssh_key_needed(HOST)], [])


def test_a_computer_with_another_key_is_not_signed_in_to(computer, private_key):
    # Arrange
    credential = _credential(computer, private_key, computer.shows())
    computer.key = paramiko.ECDSAKey.generate()
    # Act
    answer = _refusal(credential)
    # Assert
    assert (answer, computer.tried) == ([ssh_key_changed(HOST)], [])


def test_a_computer_with_a_key_of_another_kind_is_not_signed_in_to(
    computer, private_key
):
    # Arrange
    credential = _credential(computer, private_key, computer.shows())
    computer.key = paramiko.RSAKey.generate(2048)
    # Act
    _refusal(credential)
    # Assert
    assert computer.tried == []


# -- the ssh program ---------------------------------------------------------------


def _ssh(computer, private_key, host_key):
    argv = ssh_probe_argv(
        ssh_port=computer.port,
        ssh_key=private_key,
        ssh_user="me",
        ssh_host=HOST,
        host_key=host_key,
        connect_timeout=5,
    )
    argv.insert(1, "-N")  # sign in, start nothing
    try:
        return subprocess.run(
            argv, capture_output=True, text=True, timeout=6, env=minimal_ssh_env()
        ).stderr
    except subprocess.TimeoutExpired:
        return "stays connected"


def test_ssh_signs_in_to_the_known_computer(computer, private_key):
    # Arrange
    known = computer.shows()
    # Act
    _ssh(computer, private_key, known)
    # Assert
    assert "key" in computer.tried


def test_ssh_does_not_sign_in_to_a_computer_with_another_key(computer, private_key):
    # Arrange
    known = computer.shows()
    computer.key = paramiko.ECDSAKey.generate()
    # Act
    said = _ssh(computer, private_key, known)
    # Assert
    assert (ssh_failed(HOST, said), computer.tried) == (ssh_key_changed(HOST), [])


def test_any_other_failure_keeps_the_usual_sentence():
    # Arrange
    said = "Permission denied (publickey)."
    # Act
    answer = ssh_failed(HOST, said)
    # Assert
    assert answer == ssh_did_not_work(HOST)


def test_the_known_key_lies_where_only_this_process_reads(computer):
    # Arrange
    options = key_options(HOST, computer.shows())
    # Act
    file = next(o for o in options if o.startswith("UserKnownHostsFile=")).split(
        "=", 1
    )[1]
    mode = subprocess.run(
        ["stat", "-c", "%a", file], capture_output=True, text=True, check=True
    ).stdout.strip()
    # Assert
    assert mode == "600"


# -- the page -----------------------------------------------------------------------


@pytest.fixture
def person(client, computer, private_key, db):
    """A signed-in person with one saved connection whose computer is not known yet."""
    from django.contrib.auth.models import User

    user = User.objects.create_user(username="ssh-keys")
    client.force_login(user)
    client.cookies["django_language"] = "en"
    Path(private_key + ".pub").write_text("ssh-ed25519 AAAA test\n")
    credential = RemoteCredential.objects.create(
        user=user,
        name="Mine",
        ssh_host=HOST,
        ssh_port=computer.port,
        ssh_username="me",
        ssh_public_key="",
        ssh_key_fingerprint="",
        private_key_path=private_key,
    )
    return SimpleNamespace(client=client, credential=credential)


def _press(person, action, **more) -> str:
    """Press a button of the page; the page as it stands afterwards."""
    form = {"action": action, "credential_id": person.credential.id, **more}
    return person.client.post(PAGE, form, follow=True).content.decode()


BUTTONS = pytest.mark.parametrize(
    "action, more", [("test", {}), ("ssh_copy_id", {"ssh_password": "once"})]
)


@BUTTONS
def test_the_first_press_shows_the_key(person, computer, action, more):
    # Arrange
    shown = fingerprint(computer.shows())
    # Act
    page = _press(person, action, **more)
    # Assert
    assert f"shows the key {shown}" in page


@BUTTONS
def test_the_first_press_sends_no_password_and_no_sign_in(
    person, computer, action, more
):
    # Arrange
    button = action
    # Act
    _press(person, button, **more)
    # Assert
    assert computer.tried == []


def test_the_form_for_the_password_is_there_again(person):
    # Arrange
    button = "ssh_copy_id"
    # Act
    page = _press(person, button, ssh_password="once")  # noqa: S106
    # Assert
    assert 'name="ssh_password"' in page


def test_the_second_press_signs_in(person, computer):
    # Arrange
    _press(person, "test")
    # Act
    _press(person, "test")
    # Assert
    assert "key" in computer.tried


def test_a_changed_key_is_told_on_the_page(person, computer):
    # Arrange
    _press(person, "test")
    computer.key = paramiko.ECDSAKey.generate()
    # Act
    page = _press(person, "test")
    # Assert
    assert "shows another key than the one stored for it" in page


def test_after_renewing_the_new_key_is_shown(person, computer):
    # Arrange
    _press(person, "test")
    computer.key = paramiko.ECDSAKey.generate()
    _press(person, "renew_host_key")
    # Act
    page = _press(person, "test")
    # Assert
    assert f"shows the key {fingerprint(computer.shows())}" in page


def test_nobody_renews_the_key_of_somebody_else(person, computer):
    # Arrange
    from django.contrib.auth.models import User

    _press(person, "test")
    person.client.force_login(User.objects.create_user(username="other"))
    # Act
    _press(person, "renew_host_key")
    # Assert
    assert RemoteCredential.objects.get().host_key == computer.shows()


# EOF
