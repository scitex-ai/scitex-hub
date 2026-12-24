"""Open an SSH connection to a person's own computer with paramiko.

The host is looked up and checked once (:func:`ssh_safety.ssh_address`) and the
connection goes to that address. Only the person's key is offered: no key and
no agent of this server.
"""

from __future__ import annotations

import paramiko

from .ssh_safety import ssh_address


def connect_ssh(credential, *, timeout: float = 10, resolve=None):
    """A connected ``SSHClient``; ``ValidationError`` when the host is refused."""
    address = ssh_address(credential.ssh_host, credential.ssh_port, resolve=resolve)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=address,
            port=int(credential.ssh_port),
            username=credential.ssh_username,
            key_filename=credential.private_key_path,
            look_for_keys=False,
            allow_agent=False,
            timeout=timeout,
            banner_timeout=timeout,
            auth_timeout=timeout,
        )
    except BaseException:
        client.close()
        raise
    return client
