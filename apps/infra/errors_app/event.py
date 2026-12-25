"""Turn a ``logging.LogRecord`` into a scrubbed ``scitex.error-event/v1`` dict.

Pure Python plus contextvars: no model imports, so the logging handler that
calls this can be constructed by ``dictConfig`` before the app registry is
ready. Everything textual goes through :mod:`.scrub` here, BEFORE the event is
queued -- nothing unscrubbed ever leaves the emitting thread.

The dict shape is the versioned contract a future intake API (and the
scitex-logging client) will share; see the design note.
"""

from __future__ import annotations

import logging
import os
import re
import socket
import sys
import traceback
from datetime import datetime, timezone
from functools import lru_cache

from . import fingerprint
from .context import current_request
from .scrub import scrub_text

SCHEMA = "scitex.error-event/v1"

#: One line of a traceback, logged as its own record. Some libraries log a
#: traceback LINE BY LINE at ERROR (paramiko's transport does, for every SSH
#: scanner that hits the gateway): each line would otherwise become its own
#: group -- 17 groups and ~1,600 events in 75 minutes on dev. These records
#: are folded into one group per logger and calling function.
_TRACEBACK_FRAGMENT = re.compile(
    r"^(?:Traceback \(most recent call last\):"
    r'|\s*File ".*", line \d+'
    r"|During handling of the above exception"
    r"|The above exception was the direct cause"
    r"|\s*[~^]+\s*$"
    r"|\s+\S"
    r"|\s*$)"
)
FOLDED_TITLE = "traceback logged line by line (one record per line)"


def is_traceback_fragment(message: str) -> bool:
    return bool(_TRACEBACK_FRAGMENT.match(message.split("\n", 1)[0]))
MESSAGE_LIMIT = 4096
STACK_LIMIT = 32768


@lru_cache(maxsize=1)
def process_role() -> str:
    argv = " ".join(os.path.basename(a) for a in sys.argv[:4]).lower()
    if "celery" in argv:
        if " beat" in f" {argv}":
            return "celery-beat"
        return "celery-worker"
    for name in ("daphne", "uvicorn", "gunicorn", "runserver", "pytest"):
        if name in argv:
            return name
    return "web"


def release() -> str:
    """Version + build id (+ image digest when the deployment passes it)."""
    try:
        from django.conf import settings

        version = getattr(settings, "SCITEX_HUB_VERSION", "") or ""
    except Exception:
        version = ""
    build = os.environ.get("SCITEX_HUB_BUILD_ID", "")
    digest = os.environ.get("SCITEX_HUB_IMAGE_DIGEST", "")
    out = version + (f"+{build}" if build else "")
    if digest:
        out += f"@{digest.split(':')[-1][:12]}"
    return out[:128]


def classify_source(logger_name: str, role: str) -> str:
    name = logger_name or ""
    if name.startswith("celery.beat") or role == "celery-beat":
        return "beat"
    if name.startswith(("django.channels", "daphne", "channels")):
        return "channels"
    if name.startswith("celery") or role == "celery-worker":
        return "celery"
    return "django"


def _user_id(request) -> int | None:
    """The user's id WITHOUT triggering a query.

    ``request.user`` is a lazy object; evaluating it from a logging handler
    could run a session query inside a broken transaction. Only an already
    resolved user is read.
    """
    user = getattr(request, "__dict__", {}).get("user")
    if user is None:
        return None
    wrapped = getattr(user, "_wrapped", user)
    try:
        from django.utils.functional import empty

        if wrapped is empty:
            return None
    except Exception:
        pass
    if not getattr(wrapped, "is_authenticated", False):
        return None
    pk = getattr(wrapped, "pk", None)
    return int(pk) if isinstance(pk, int) else None


def _app_label(request, logger_name: str) -> str:
    if request is not None:
        match = getattr(request, "resolver_match", None)
        label = match and (match.app_name or match.namespace)
        if label:
            return str(label)[:64]
        path = getattr(request, "path", "") or ""
        first = path.strip("/").split("/", 1)[0]
        return first[:64]
    parts = (logger_name or "").split(".")
    if len(parts) >= 3 and parts[0] == "apps":
        return parts[2][:64]
    return ""


def _exc_type_name(etype) -> str:
    module = getattr(etype, "__module__", "") or ""
    name = getattr(etype, "__qualname__", getattr(etype, "__name__", "Exception"))
    return name if module in ("builtins", "") else f"{module}.{name}"


def build_event(record: logging.LogRecord) -> dict:
    try:
        message = record.getMessage()
    except Exception:  # a bad format string must not break capture
        message = str(record.msg)
    message = scrub_text(message, limit=MESSAGE_LIMIT)

    exc_type = ""
    frames: list[str] = []
    stack = ""
    fp_message = message
    exc_info = record.exc_info
    if exc_info and exc_info[0] is not None:
        etype, evalue, tb = exc_info
        exc_type = _exc_type_name(etype)
        extracted = traceback.extract_tb(tb) if tb is not None else []
        frames = fingerprint.top_frames((f.filename, f.name) for f in extracted)
        stack = "".join(traceback.format_exception(etype, evalue, tb))
        fp_message = scrub_text(str(evalue), limit=MESSAGE_LIMIT)
    else:
        frames = [f"{fingerprint.module_of(record.pathname)}:{record.funcName}"]
        if record.stack_info:
            stack = record.stack_info
    stack = scrub_text(stack, limit=STACK_LIMIT)

    request = current_request() or getattr(record, "request", None)
    method = path = ""
    user_id = None
    if request is not None:
        method = str(getattr(request, "method", "") or "")[:8]
        # path only: query strings carry tokens and are never stored
        path = scrub_text(getattr(request, "path", "") or "", limit=500)
        user_id = _user_id(request)

    role = process_role()
    source = classify_source(record.name, role)
    if not exc_type and is_traceback_fragment(message):
        fp_message = FOLDED_TITLE
        title = f"{record.name}: {FOLDED_TITLE}"
    elif exc_type:
        short = exc_type.rsplit(".", 1)[-1]
        title = f"{short}: {fp_message.splitlines()[0] if fp_message else ''}"
    else:
        title = message.splitlines()[0] if message else record.name
    return {
        "schema": SCHEMA,
        "fingerprint": fingerprint.compute(
            source, exc_type, record.name, fp_message, frames
        ),
        "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc),
        "level": record.levelname,
        "logger": record.name[:255],
        "source": source,
        "exc_type": exc_type[:255],
        "title": title[:255],
        "culprit": (frames[-1] if frames else "")[:255],
        "message": message,
        "stacktrace": stack,
        "request_method": method,
        "request_path": path[:512],
        "user_id": user_id,
        "app": _app_label(request, record.name),
        "release": release(),
        "hostname": socket.gethostname()[:128],
        "process_role": role,
    }
