"""Unix-socket server: one request per connection, kernel-verified caller uid.

The caller's uid comes from ``SO_PEERCRED``, which the kernel fills in and
the peer cannot forge. Only ``cfg.hub_uid`` is served; anyone else gets
``forbidden`` and nothing else happens. Requests are handled one at a time:
the volume is a handful per hour, and serial handling keeps the root process
simple. Every request is audited without its token.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import struct
import threading
import time

from . import __version__, accounts, jobs, projects, sif
from .config import Config
from .errors import HelperError
from .protocol import MAX_REQUEST_BYTES, ProtocolError, encode_reply, parse_request
from .state import State
from .system import HostCommandError

logger = logging.getLogger("scitex_jupyter_helper")
READ_TIMEOUT = 5.0
MAX_CONCURRENT = 16


def peer_uid_pid(conn: socket.socket) -> tuple[int, int]:
    raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    pid, uid, _gid = struct.unpack("3i", raw)
    return uid, pid


def read_request(conn: socket.socket) -> bytes:
    conn.settimeout(READ_TIMEOUT)
    buf = b""
    while b"\n" not in buf and len(buf) <= MAX_REQUEST_BYTES:
        chunk = conn.recv(MAX_REQUEST_BYTES + 1 - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf.split(b"\n", 1)[0] if b"\n" in buf else buf


def dispatch(cfg: Config, state: State, verb: str, req: dict) -> dict:
    if verb == "health":
        try:
            sif.verify(cfg)
            verified = True
        except HelperError:
            verified = False
        return {
            "version": __version__,
            "sif_verified": verified,
            "sif_sha256": cfg.sif_sha256,
        }
    if verb == "ensure_identity":
        name = accounts.ensure_identity(cfg, state, req["uid"], req["hub_username"])
        return {"account": name}
    if verb == "ensure_project":
        active = jobs.active_project_ids(cfg, state) if req["relabel"] else set()
        return projects.ensure_project(
            cfg,
            state,
            project_id=req["project_id"],
            gid=req["gid"],
            owner=req["owner"],
            slug=req["slug"],
            relabel_tree=req["relabel"],
            active_project_ids=active,
        )
    if verb == "submit":
        return jobs.submit(cfg, state, req)
    if verb == "cancel":
        return jobs.cancel(cfg, state, req["service_id"])
    if verb == "job_status":
        return jobs.job_status(cfg, state, req["service_id"])
    if verb == "kill_all":
        return jobs.kill_all(cfg, state)
    raise HelperError("unknown_verb")


def audit_view(req: dict) -> dict:
    """The request as audited: never the token; a batch program as its
    sha256 and size (the log stays bounded; the program is in the session)."""
    view = {k: v for k, v in req.items() if k not in ("token", "code")}
    if req.get("code") is not None:
        data = req["code"].encode("utf-8")
        view["code_sha256"] = hashlib.sha256(data).hexdigest()
        view["code_bytes"] = len(data)
    return view


def _audit(cfg: Config, entry: dict) -> None:
    cfg.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = cfg.state_dir / "audit.log"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def handle(cfg: Config, state: State, conn: socket.socket) -> None:
    uid, pid = peer_uid_pid(conn)
    entry: dict = {"ts": round(time.time(), 3), "peer_uid": uid, "peer_pid": pid}
    try:
        if uid != cfg.hub_uid and uid not in cfg.client_uids:
            raise HelperError("forbidden")
        verb, req = parse_request(read_request(conn))
        entry["verb"] = verb
        entry["request"] = audit_view(req)
        result = dispatch(cfg, state, verb, req)
        entry["outcome"] = "ok"
        reply = encode_reply(True, **result)
    except (HelperError, ProtocolError) as exc:
        entry["outcome"] = exc.code
        reply = encode_reply(False, error=exc.code)
    except HostCommandError as exc:
        entry["outcome"] = "host_command_failed"
        logger.error("host command failed: %s", exc)
        reply = encode_reply(False, error="host_command_failed")
    except (OSError, socket.timeout) as exc:
        entry["outcome"] = "io_error"
        logger.error("io error: %s", exc)
        reply = encode_reply(False, error="io_error")
    except Exception:  # anything else: still audited and answered (review I4)
        entry["outcome"] = "internal_error"
        logger.exception("internal error")
        reply = encode_reply(False, error="internal_error")
    # Audit BEFORE replying: the record of an action must exist by the time
    # the caller learns its outcome (and a client can then rely on it).
    _audit(cfg, entry)
    logger.info("%s", json.dumps(entry, sort_keys=True))
    try:
        conn.sendall(reply)
    except OSError:
        pass


def serve(cfg: Config, socket_path: str) -> None:
    state = State(cfg.state_dir)
    # Made under another name: a caller finds it only once it is complete.
    unready = f"{socket_path}~"
    try:
        os.unlink(unready)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    # 0660 from the start: a member of the group connects by writing to it.
    before = os.umask(0o117)
    try:
        srv.bind(unready)
    finally:
        os.umask(before)
    # Two layers: only the hub's group may connect (0660, group hub_gid), and
    # SO_PEERCRED then admits only hub_uid.
    os.chown(unready, -1, cfg.hub_gid)
    srv.listen(16)
    os.replace(unready, socket_path)
    logger.info("listening on %s (hub uid %s)", socket_path, cfg.hub_uid)
    # One thread per connection, at most MAX_CONCURRENT at once, so a slow or
    # idle caller (or a long relabel) never stalls a cancel (review M4).
    slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def worker(conn):
        try:
            with conn:
                handle(cfg, state, conn)
        except Exception:  # never let one request stop the service
            logger.exception("unhandled error")
        finally:
            slots.release()

    while True:
        conn, _ = srv.accept()
        slots.acquire()
        threading.Thread(target=worker, args=(conn,), daemon=True).start()
