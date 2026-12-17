"""Serve a turn from an entry's fallback while its own endpoint is down.

An entry may name a ``fallback`` (another listed entry's label or id, or
``"default"`` for the deployment default). Before the turn, its endpoint is
probed (``GET {api_base}/models``, at most a few seconds); the answer is cached
briefly so a down endpoint costs one probe, not one per turn. The probe sends
the entry's current key (an ``api_key_file`` is read again for every probe and
every request, so a key rotated in place is picked up). A connect error, a
timeout, a 5xx, a refused key (401/403) or an empty key counts as down; any
other answer as up.
While it is down the fallback serves the turn and the pane says so in one
neutral line, never as an error.

An entry with ``fallback_after_seconds`` (TSUBAME: its serving windows switch
with a gap of a few seconds) keeps its own model through a short gap: the
turn shows one "switching, please wait" line and probes again with backoff;
only an outage older than that many seconds (counted from its first failed
probe) moves the turn to the fallback, and later turns of the same outage go
there at once. Without a fallback (operator, 2026-12-17: nothing goes to an
external service automatically) the turn then ends with one plain line, "our
own AI is paused, try again shortly"; no model is called and no error shown.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.utils import translation
from django.utils.translation import gettext as _

from . import destinations

logger = logging.getLogger(__name__)


def _setting(name: str, default: float) -> float:
    try:
        return float(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default


def _probe(entry) -> bool:
    request = urllib.request.Request(f"{entry.api_base}/models", method="GET")
    key = entry.api_key()
    if (entry.api_key_file or entry.api_key_env) and not key:
        return False  # a key file emptied between windows: down, not a crash
    if key:
        request.add_header("Authorization", f"Bearer {key}")
    timeout = _setting("SCITEX_HUB_ASSISTANT_HEALTH_TIMEOUT_SECONDS", 5)
    try:
        with urllib.request.urlopen(request, timeout=timeout):
            return True
    except urllib.error.HTTPError as exc:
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


def _fallback_of(entry, user):
    wanted = (entry.fallback or "").strip()
    if not wanted:
        return None
    listed = [e for e in destinations.catalog(user) if e.id != entry.id]
    if wanted == "default":
        default = destinations.configured_default()
        return next((e for e in listed if default and e.id == default.id), None)
    return next(
        (e for e in listed if e.label == wanted or e.destination.matches(wanted)), None
    )


def _fallback_note(substitute, language: str | None) -> str:
    with translation.override(language or translation.get_language()):
        return _("Our own AI is resting, so %(label)s answered.") % {
            "label": substitute.label
        }


def serving_entry(entry, user, language: str | None = None):
    """``(entry that serves the turn, note or None)``, without waiting."""
    if not entry.fallback or is_up(entry):
        return entry, None
    substitute = _fallback_of(entry, user)
    if substitute is None:
        return entry, None
    return substitute, _fallback_note(substitute, language)


@dataclass(frozen=True)
class Serving:
    """Who serves the turn, and the note the answer starts with (or None).

    ``entry`` None: nobody serves it (the endpoint is down past its window and
    there is no fallback); ``note`` is then the whole answer.
    """

    entry: object
    note: str | None = None


def _paused_note(entry, language: str | None) -> str:
    with translation.override(language or translation.get_language()):
        return _(
            "Our own AI (%(name)s) is paused. Please wait a little and try again."
        ) % {"name": entry.provider or entry.label}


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


async def serving_events(entry, user, language: str | None = None):
    """Events while the turn waits for *entry* (``waiting``), then ``Serving``.

    Without ``fallback_after_seconds`` this is :func:`serving_entry`. With it,
    a short gap is waited out on the same model (probes with backoff); an
    outage older than the window goes to the fallback with its note.
    """
    from asgiref.sync import sync_to_async

    grace = float(getattr(entry, "fallback_after_seconds", 0) or 0)
    if grace <= 0:
        served, note = await sync_to_async(serving_entry)(entry, user, language)
        yield Serving(served, note)
        return
    if await sync_to_async(is_up)(entry):
        yield Serving(entry)
        return
    since_key = _key("down-since", entry)
    since = cache.get(since_key)
    if since is None:
        since = time.time()
        cache.set(since_key, since, 3600)
    deadline = since + grace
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
            yield Serving(entry)
            return
        delay = min(delay * 2, longest)
    substitute = await sync_to_async(_fallback_of)(entry, user)
    if substitute is None:
        logger.warning(
            "assistant destination %s down for over %ss: paused", entry.label, grace
        )
        yield Serving(None, _paused_note(entry, language))
        return
    logger.warning(
        "assistant destination %s down for over %ss: falling back", entry.label, grace
    )
    yield Serving(substitute, _fallback_note(substitute, language))


# EOF
