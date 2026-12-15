"""Client for the host JupyterLab helper (``scitex-jupyter-helper``).

The hub never submits a JupyterLab job itself. It asks the root helper on the
SLURM host over a Unix socket. The helper checks the caller's uid (SO_PEERCRED)
and every field, then submits the fixed job script as the user's compute uid
inside host Apptainer. Protocol: one JSON object per connection, one JSON
reply; see deployment/host-setup/jupyter-helper/README.md.

Errors are raised as :class:`HelperError` with the helper's error code, so a
refusal can never be mistaken for success.
"""

from __future__ import annotations

import json
import socket
from dataclasses import dataclass

TIMEOUT = 30.0
MAX_REPLY_BYTES = 64 * 1024


class HelperError(Exception):
    """The helper refused, failed, or could not be reached."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True)
class HelperClient:
    socket_path: str
    timeout: float = TIMEOUT

    def call(self, verb: str, **fields) -> dict:
        request = json.dumps({"verb": verb, **fields}).encode() + b"\n"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(self.socket_path)
                sock.sendall(request)
                raw = b""
                while b"\n" not in raw and len(raw) <= MAX_REPLY_BYTES:
                    chunk = sock.recv(MAX_REPLY_BYTES)
                    if not chunk:
                        break
                    raw += chunk
        except (OSError, socket.timeout) as exc:
            raise HelperError("unreachable", str(exc)) from exc
        try:
            reply = json.loads(raw.split(b"\n", 1)[0].decode())
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HelperError("bad_reply") from None
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            code = (
                reply.get("error", "refused")
                if isinstance(reply, dict)
                else "bad_reply"
            )
            raise HelperError(str(code))
        return reply

    # Thin, typed wrappers: the field names here ARE the helper's schema.
    def health(self) -> dict:
        return self.call("health")

    def ensure_identity(self, uid: int, hub_username: str) -> dict:
        return self.call("ensure_identity", uid=uid, hub_username=hub_username)

    def ensure_project(
        self, *, project_id: int, gid: int, owner: str, slug: str, relabel: bool
    ) -> dict:
        return self.call(
            "ensure_project",
            project_id=project_id,
            gid=gid,
            owner=owner,
            slug=slug,
            relabel=relabel,
        )

    def submit(
        self,
        *,
        service_id: str,
        project_id: int,
        uid: int,
        token: str,
        mode: str,
        cpus: int,
        mem_gb: int,
        time_min: int,
        workload: str = "jupyter",
    ) -> dict:
        # The default is omitted, so a helper that predates workloads still
        # accepts every JupyterLab start.
        extra = {} if workload == "jupyter" else {"workload": workload}
        return self.call(
            "submit",
            service_id=service_id,
            project_id=project_id,
            uid=uid,
            token=token,
            mode=mode,
            cpus=cpus,
            mem_gb=mem_gb,
            time_min=time_min,
            **extra,
        )

    def submit_batch(
        self,
        *,
        service_id: str,
        project_id: int,
        uid: int,
        mode: str,
        cpus: int,
        mem_gb: int,
        time_min: int,
        code: str,
    ) -> dict:
        """A short Python program (``code``) as the user's uid, no network."""
        return self.call(
            "submit",
            service_id=service_id,
            project_id=project_id,
            uid=uid,
            mode=mode,
            cpus=cpus,
            mem_gb=mem_gb,
            time_min=time_min,
            workload="batch",
            code=code,
        )

    def job_status(self, service_id: str) -> dict:
        return self.call("job_status", service_id=service_id)

    def cancel(self, service_id: str) -> dict:
        return self.call("cancel", service_id=service_id)
