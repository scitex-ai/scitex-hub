"""Whether the destination the user chose can serve the turn; never another one.

Operator, 2026-12-22: "Making it a fallback is not OK; switching by hand is
fine." A turn goes to the destination the user picked in the pane, or to none.
Nothing here, or anywhere else, moves a turn to a different model or provider.

Before the turn, the chosen entry's endpoint is probed (``GET
{api_base}/models``, at most a few seconds); the answer is cached briefly so a
down endpoint costs one probe, not one per turn. The probe sends the entry's
current key (an ``api_key_file`` is read again for every probe and every
request, so a key rotated in place is picked up). A connect error, a timeout, a
5xx other than 501, a refused key (401/403) or an emptied key file counts as
down; any other answer (501 included: the server answered, it only lacks the
route) as up. The probe names itself (``User-Agent: scitex-hub``): Groq's
Cloudflare refuses Python's default ``Python-urllib`` agent with 403 (error
1010) before the key is even read, which marked every Groq model as down.
An entry whose key variable is unset is probed without a key,
so a keyless local endpoint stays usable and a keyed one answers 401.

Down, the turn fails honestly: one plain error line in the pane says that
model is unavailable right now and that another model can be picked in the
pane's model switcher. No model is called.

An entry with ``wait_through_gap_seconds`` (TSUBAME: its serving windows
switch with a gap of a few seconds) is waited for, on the SAME model: the turn
shows one "switching, please wait" line and probes again with backoff. Only an
outage older than that many seconds (counted from its first failed probe)
ends the turn with the error line, and later turns of the same outage end so
at once.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.cache import cache
from django.utils import translation
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)

#: Sent with every probe. Not Python's default agent: Cloudflare-fronted
#: providers (Groq) refuse "Python-urllib/*" with 403 error 1010.
PROBE_USER_AGENT = "scitex-hub (assistant destination probe)"


def _setting(name: str, default: float) -> float:
    try:
        return float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _probe(entry) -> bool:
    request = urllib.request.Request(
        f"{entry.api_base}/models",
        method="GET",
        headers={"User-Agent": PROBE_USER_AGENT},
    )
    key = entry.api_key()
    if entry.api_key_file and not key:
        return False  # a key file emptied between windows: down, not a crash
    if key:
        request.add_header("Authorization", f"Bearer {key}")
    timeout = _setting("SCITEX_HUB_ASSISTANT_HEALTH_TIMEOUT_SECONDS", 5)
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            return True
    except urllib.error.HTTPError as exc:
        if exc.code == 501:
            return True  # answering, without a /models route
        return exc.code < 500 and exc.code not in (401, 403)
    except (OSError, ValueError):
        return False


def _key(kind: str, entry) -> str:
    return (
        f"assistant-{kind}:" + hashlib.sha256(entry.api_base.encode()).hexdigest()[:24]
    )


def is_up(entry) -> bool:
    """Whether *entry*'s endpoint answers, cached for a short while."""
    if not entry.api_base:
        return True
    name = _key("up", entry)
    known = cache.get(name)
    if known is None:
        known = _probe(entry)
        if not known:
            logger.warning("assistant destination %s is not answering", entry.label)
        cache.set(
            name, known, _setting("SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS", 30)
        )
    return known


@dataclass(frozen=True)
class Serving:
    """The turn's outcome: the chosen ``entry`` serves it, or ``refusal`` ends it.

    ``refusal`` is the ``error`` event the pane shows when the chosen entry is
    down; ``entry`` is then None and no model is called.
    """

    entry: object
    refusal: dict | None = None


def down_event(entry, language: str | None) -> dict:
    """The error event for a chosen destination that is down: one plain line."""
    with translation.override(language or translation.get_language()):
        message = _(
            "%(label)s is unavailable right now. You can pick another model "
            "in the pane's model switcher."
        ) % {"label": entry.label}
    return {
        "type": "error",
        "category": "model_unavailable",
        "message": message,
        "model": entry.label,
        "error": "AI destination unavailable",
        "retry_after": None,
        "support_id": "",
    }


def _switching_event(language: str | None) -> dict:
    with translation.override(language or translation.get_language()):
        return {"type": "waiting", "text": _("Switching over. Please wait a moment…")}


def _mark_up(entry) -> None:
    cache.delete(_key("down-since", entry))
    cache.set(
        _key("up", entry),
        True,
        _setting("SCITEX_HUB_ASSISTANT_HEALTH_CACHE_SECONDS", 30),
    )


async def _waited_out(entry, language: str | None):
    """``waiting`` events while a short gap lasts; ends with ``True`` if it closed."""
    since_key = _key("down-since", entry)
    since = cache.get(since_key)
    if since is None:
        since = time.time()
        cache.set(since_key, since, 3600)
    deadline = since + entry.wait_through_gap_seconds
    delay = _setting("SCITEX_HUB_ASSISTANT_RETRY_INITIAL_SECONDS", 1)
    longest = _setting("SCITEX_HUB_ASSISTANT_RETRY_MAX_SECONDS", 8)
    announced = False
    while time.time() < deadline:
        if not announced:
            yield _switching_event(language)
            announced = True
        await asyncio.sleep(max(0.0, min(delay, deadline - time.time())))
        if await sync_to_async(_probe)(entry):
            await sync_to_async(_mark_up)(entry)
            yield True
            return
        delay = min(delay * 2, longest)
    yield False


async def serving_events(entry, language: str | None = None):
    """Events while the turn waits for *entry* (``waiting``), then ``Serving``.

    Up: *entry* serves. Down: a gap shorter than ``wait_through_gap_seconds``
    is waited out on the same model; otherwise the turn is refused with
    :func:`down_event`. No other destination is ever chosen.
    """
    if await sync_to_async(is_up)(entry):
        yield Serving(entry)
        return
    if entry.wait_through_gap_seconds > 0:
        async for item in _waited_out(entry, language):
            if item is True:
                yield Serving(entry)
                return
            if item is not False:
                yield item
    logger.warning("assistant destination %s is down: turn refused", entry.label)
    yield Serving(None, down_event(entry, language))


# EOF
