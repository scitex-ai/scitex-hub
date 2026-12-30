"""The key by which a person's own computer is recognised (its SSH host key).

The first time, :func:`read_host_key` asks the computer for its key and sends
nothing else. The person sees the fingerprint and the key is stored with the
connection (``RemoteCredential.host_key``). From then on every connection, by
paramiko or by an ssh program, compares: another key ends it before a password
or a sign-in is sent. The person can have the stored key removed and look again.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path

from .ssh_safety import HostNotReached, ssh_address

#: ``ssh-ed25519 AAAA...``: the type and the key, as in a known_hosts line.
_HOST_KEY = re.compile(r"[a-z0-9@.-]{3,60} [A-Za-z0-9+/]+={0,2}")
#: What ssh says when the key is not the stored one.
_CHANGED = "Host key verification failed"


def read_host_key(ssh_host, ssh_port, *, timeout: float = 10, resolve=None) -> str:
    """The key the computer shows now; nothing about the person is sent.

    ``HostNotReached`` when the host is refused, does not answer or is no SSH
    server.
    """
    import socket

    import paramiko

    from .services.failed_answer import ssh_did_not_work

    address = ssh_address(ssh_host, ssh_port, resolve=resolve)
    try:
        with socket.create_connection((address, int(ssh_port)), timeout) as wire:
            transport = paramiko.Transport(wire)
            try:
                transport.start_client(timeout=timeout)
                key = transport.get_remote_server_key()
            finally:
                transport.close()
    except (OSError, EOFError, paramiko.SSHException) as exc:
        raise HostNotReached(ssh_did_not_work(ssh_host)) from exc
    return f"{key.get_name()} {key.get_base64()}"


def fingerprint(host_key: str) -> str:
    """``SHA256:...`` as ``ssh-keygen -l`` prints it; empty without a key."""
    _type, _, data = host_key.partition(" ")
    if not data:
        return ""
    digest = hashlib.sha256(base64.b64decode(data)).digest()
    return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


def stored(ssh_host, host_key: str) -> str:
    """*host_key*, or ``HostNotReached`` that says to look at the key first."""
    from .services.failed_answer import ssh_key_needed

    if not _HOST_KEY.fullmatch(host_key or ""):
        raise HostNotReached(ssh_key_needed(ssh_host))
    return host_key


def key_options(ssh_host, host_key: str) -> list[str]:
    """Options for ssh, sshfs and rsync's ssh: this key and no other."""
    name = ssh_host.strip("[]").lower()
    return [
        "-o", f"HostKeyAlias={name}",
        "-o", f"UserKnownHostsFile={_known_hosts(name, stored(ssh_host, host_key))}",
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", "UpdateHostKeys=no",
        "-o", "StrictHostKeyChecking=yes",
    ]  # fmt: skip


def ssh_failed(ssh_host, stderr) -> str:
    """What to tell a person when an ssh program ended with *stderr*."""
    from .services.failed_answer import ssh_did_not_work, ssh_key_changed

    if _CHANGED in (stderr or ""):
        return ssh_key_changed(ssh_host)
    return ssh_did_not_work(ssh_host)


def _known_hosts(name: str, host_key: str) -> Path:
    """A file with this one line, in a folder only this process's user can open.

    Named after its content, so it is the same file at every connection and a
    mounted folder finds it again when it reconnects.
    """
    folder = Path(tempfile.gettempdir()) / f"scitex-hub-known-hosts-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    found = folder.lstat()
    if (
        not stat.S_ISDIR(found.st_mode)
        or found.st_uid != os.getuid()
        or found.st_mode & 0o077
    ):
        raise PermissionError(f"{folder} is not a private folder of this process")
    line = f"{name} {host_key}\n"
    file = folder / hashlib.sha256(line.encode()).hexdigest()
    handle, fresh = tempfile.mkstemp(dir=folder)
    with os.fdopen(handle, "w") as out:
        out.write(line)
    os.replace(fresh, file)
    return file


# EOF
