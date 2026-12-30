#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A person's own computer is reached at a public address with the person's key.

The host is looked up once (``ssh_safety.ssh_address``) and every way to
connect goes to the address found there. Whatever does not work gets the same
sentence. A look-up is passed in, so no test asks a name server. One assertion
per test (STX-TQ007).
"""

from __future__ import annotations

import socket
import threading
from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError

from apps.infra.project_app.models import RemoteCredential
from apps.infra.project_app.services.failed_answer import ssh_did_not_work
from apps.infra.project_app.services.project_service_manager import (
    ProjectServiceManager,
)
from apps.infra.project_app.services.remote_project_manager import (
    RemoteProjectManager,
)
from apps.infra.project_app.ssh_connect import connect_ssh
from apps.infra.project_app.ssh_safety import (
    ssh_address,
    ssh_copy_id_argv,
    ssh_login_argv,
    ssh_probe_argv,
    ssh_remote_target,
)
from apps.infra.project_app.url_safety import _resolve_public_addresses

pytestmark = pytest.mark.security

HOST = "cluster.example.org"
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILvJkiONQqS3yiH2zq3/kARNhj4HYGGaEniWM08eaZPr"
)
INTERNAL = [
    "10.0.0.5",
    "172.17.0.1",
    "192.168.1.7",
    "100.64.0.9",
    "127.0.0.1",
    "169.254.169.254",
    "0.0.0.0",
    "localhost",
    "[::1]",
    "2130706433",
    "0x7f.1",
    "127.1",
]


def _found(*addresses):
    """A look-up that answers with ``addresses``."""
    return lambda host, port: [(socket.AF_INET, address) for address in addresses]


@pytest.fixture
def named(settings):
    """The operator named HOST as a computer inside the network."""
    settings.SCITEX_HUB_SSH_INTERNAL_HOSTS = [HOST]
    return settings


# -- the address --------------------------------------------------------------


@pytest.mark.parametrize("host", INTERNAL)
def test_an_internal_host_is_refused(host):
    # Arrange
    given = host
    # Act
    refused = pytest.raises(ValidationError)
    # Assert
    with refused:
        ssh_address(given, 22)


def test_a_public_host_is_reached_at_the_address_that_was_checked():
    # Arrange
    look_up = _found("203.0.114.9", "203.0.114.10")
    # Act
    address = ssh_address(HOST, 22, resolve=look_up)
    # Assert
    assert address == "203.0.114.9"


@pytest.mark.parametrize("port", [2222, 3000, 5432, "x", None, 0])
def test_another_port_is_refused(port):
    # Arrange
    look_up = _found("203.0.114.9")
    # Act
    refused = pytest.raises(ValidationError)
    # Assert
    with refused:
        ssh_address(HOST, port, resolve=look_up)


def test_a_port_of_the_operator_is_used(settings):
    # Arrange
    settings.SCITEX_HUB_SSH_PORTS = [22, 2222]
    # Act
    address = ssh_address(HOST, 2222, resolve=_found("203.0.114.9"))
    # Assert
    assert address == "203.0.114.9"


def test_a_host_the_operator_names_is_used(named):
    # Arrange
    host = HOST
    # Act
    address = ssh_address(host, 22)
    # Assert
    assert address == host


@pytest.mark.parametrize("host, port", [("10.0.0.5", 22), (HOST, 3000), ("no.invalid", 22)])
def test_every_refusal_says_the_same(host, port):
    # Arrange
    said = []
    # Act
    try:
        ssh_address(host, port)
    except ValidationError as exc:
        said = exc.messages
    # Assert
    assert said == [ssh_did_not_work(host)]


# -- the programs ---------------------------------------------------------------


def _build(what: str, host: str) -> list:
    who = {"ssh_port": 22, "ssh_user": "me", "ssh_host": host}
    if what != "target":
        who["host_key"] = HOST_KEY
    if what == "probe":
        return ssh_probe_argv(ssh_key="/k", **who)
    if what == "login":
        return ssh_login_argv(ssh_key="/k", remote_command="true", **who)
    if what == "copy-id":
        return ssh_copy_id_argv(ssh_password="p", pub_key_path="/k.pub", **who)  # noqa: S106
    return [ssh_remote_target("me", host, "/home/me")]


@pytest.mark.parametrize("what", ["probe", "login", "copy-id", "target"])
def test_no_program_is_given_an_internal_host(what):
    # Arrange
    host = "192.168.1.7"
    # Act
    refused = pytest.raises(ValidationError)
    # Assert
    with refused:
        _build(what, host)


@pytest.mark.parametrize("what", ["probe", "login"])
@pytest.mark.parametrize("option", ["IdentitiesOnly=yes", "IdentityAgent=none", "/dev/null"])
def test_only_the_key_of_the_person_is_offered(named, what, option):
    # Arrange
    host = HOST
    # Act
    argv = _build(what, host)
    # Assert
    assert option in argv


@pytest.mark.parametrize("what", ["probe", "login", "copy-id"])
def test_the_host_key_is_filed_under_the_name(named, what):
    # Arrange
    host = HOST
    # Act
    argv = _build(what, host)
    # Assert
    assert f"HostKeyAlias={host}" in argv


def _project(tmp_path):
    """A remote project whose host is inside the network."""
    key = tmp_path / "id_test"
    key.write_text("PRIVATE")
    config = SimpleNamespace(
        ssh_host="192.168.1.7",
        ssh_port=22,
        ssh_username="me",
        remote_path="/home/me",
        remote_credential=SimpleNamespace(
            private_key_path=str(key), host_key=HOST_KEY
        ),
        is_mounted=False,
        save=lambda **_: None,
    )
    return SimpleNamespace(
        project_type="remote",
        slug="p",
        name="P",
        owner=SimpleNamespace(id=1, username="me"),
        remote_config=config,
    )


@pytest.mark.parametrize("what", ["test", "mount", "initialize"])
def test_a_project_answers_with_the_sentence_and_starts_nothing(tmp_path, what):
    # Arrange
    project, started = _project(tmp_path), []
    manager = RemoteProjectManager(project)
    manager.mount_point = tmp_path / "mnt"
    ways = {
        "test": manager.test_connection,
        "mount": manager._mount,
        "initialize": ProjectServiceManager(project)._initialize_remote,
    }
    # Act
    answer = ways[what](runner=lambda *a, **k: started.append(a))
    # Assert
    assert (answer[0], answer[-1], started) == (False, ssh_did_not_work("192.168.1.7"), [])


# -- a real connection -------------------------------------------------------------


@pytest.fixture
def listener():
    """A port of this machine that counts who knocks."""
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(0.2)
    knocks, stop = [], threading.Event()

    def wait():
        while not stop.is_set():
            try:
                visitor, _address = server.accept()
            except OSError:
                continue
            knocks.append(1)
            visitor.close()

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    yield SimpleNamespace(port=server.getsockname()[1], knocks=knocks)
    stop.set()
    thread.join()
    server.close()


def _credential(host: str, port: int):
    return SimpleNamespace(
        ssh_host=host, ssh_port=port, ssh_username="me", private_key_path="/nowhere",
        host_key=HOST_KEY,
    )


def _try(credential, **more) -> None:
    try:
        connect_ssh(credential, timeout=2, **more)
    except Exception:  # noqa: BLE001 - whatever it says, who was asked is the point
        pass


def test_no_connection_is_made_to_this_network(settings, listener):
    # Arrange
    settings.SCITEX_HUB_SSH_PORTS = [listener.port]
    # Act
    _try(_credential("127.0.0.1", listener.port))
    # Assert
    assert listener.knocks == []


def test_a_name_that_moves_after_the_check_is_not_followed(settings, listener):
    # Arrange: the second look-up would answer with this machine
    settings.SCITEX_HUB_SSH_PORTS = [listener.port]
    answers = iter([[(socket.AF_INET, "127.0.0.1")]])
    asked = []

    def look_up(host, port):
        asked.append(host)
        return next(answers)

    # Act
    _try(_credential("moves.example.org", listener.port), resolve=look_up)
    # Assert
    assert (len(asked), len(listener.knocks)) == (1, 1)


def test_the_look_up_refuses_a_host_with_one_internal_address():
    # Arrange
    host = "localhost"
    # Act
    refused = pytest.raises(ValueError, match="non-public")
    # Assert
    with refused:
        _resolve_public_addresses(host, 22)


# -- the page ------------------------------------------------------------------------


def _page(client, language, **post):
    """The SSH keys page as a signed-in person reads it (after ``post``)."""
    from django.contrib.auth.models import User

    client.force_login(User.objects.create_user(username="ssh-reader"))
    client.cookies["django_language"] = language
    address = "/accounts/settings/remote/"
    if post:
        client.post(address, post)
    return client.get(address).content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "ports, language, sentence",
    [
        ([22], "en", "Only port 22 is possible here."),
        ([22], "ja", "ここで使えるポートは22だけです。"),
        ([22, 2222], "en", "Only these ports are possible here: 22, 2222."),
        ([22, 2222], "ja", "ここで使えるポートは22, 2222だけです。"),
    ],
)
def test_the_page_names_the_ports(client, settings, ports, language, sentence):
    # Arrange
    settings.SCITEX_HUB_SSH_PORTS = ports
    # Act
    html = _page(client, language)
    # Assert
    assert sentence in html


@pytest.mark.django_db
def test_another_port_is_not_saved(client):
    # Arrange
    form = {
        "action": "add",
        "name": "Mine",
        "ssh_host": HOST,
        "ssh_port": "2222",
        "ssh_username": "me",
    }
    # Act
    _page(client, "en", **form)
    # Assert
    assert not RemoteCredential.objects.exists()


# EOF
