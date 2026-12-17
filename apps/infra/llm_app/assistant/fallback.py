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
"""

from __future__ import annotations

import hashlib
import logging
import urllib.error
import urllib.request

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


def is_up(entry) -> bool:
    """Whether *entry*'s endpoint answers, cached for a short while."""
    if not entry.api_base:
        return True
    name = "assistant-up:" + hashlib.sha256(entry.api_base.encode()).hexdigest()[:24]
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


def serving_entry(entry, user, language: str | None = None):
    """``(entry that serves the turn, note or None)``."""
    if not entry.fallback or is_up(entry):
        return entry, None
    substitute = _fallback_of(entry, user)
    if substitute is None:
        return entry, None
    with translation.override(language or translation.get_language()):
        note = _("Our own AI is resting, so %(label)s answered.") % {
            "label": substitute.label
        }
    return substitute, note


# EOF
