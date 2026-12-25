"""Open an SSH connection to a person's own computer with paramiko.

The host is looked up and checked once (:func:`ssh_safety.ssh_address`) and the
connection goes to that address. The computer must show the key stored for it
(:mod:`ssh_host_key`). Only the person's key is offered: no key and no agent of
this server.
"""

from __future__ import annotations

import paramiko
from paramiko.hostkeys import HostKeyEntry

from .services.failed_answer import ssh_key_changed
from .ssh_host_key import stored
from .ssh_safety import HostNotReached, ssh_address


def connect_ssh(credential, *, timeout: float = 10, resolve=None):
    """A connected ``SSHClient``; ``HostNotReached`` when it is not that computer."""
    address = ssh_address(credential.ssh_host, credential.ssh_port, resolve=resolve)
    port = int(credential.ssh_port)
    name = address if port == 22 else f"[{address}]:{port}"
    known = stored(credential.ssh_host, credential.host_key)
    key = HostKeyEntry.from_line(f"{name} {known}").key
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.get_host_keys().add(name, key.get_name(), key)
    try:
        client.connect(
            hostname=address,
            port=port,
            username=credential.ssh_username,
            key_filename=credential.private_key_path,
            look_for_keys=False,
            allow_agent=False,
            timeout=timeout,
            banner_timeout=timeout,
            auth_timeout=timeout,
        )
    except paramiko.BadHostKeyException as exc:
        client.close()
        raise HostNotReached(ssh_key_changed(credential.ssh_host)) from exc
    except BaseException:
        client.close()
        raise
    return client
