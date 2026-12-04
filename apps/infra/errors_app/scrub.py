"""Remove secrets and personal paths from error events BEFORE they are queued.

Everything that reaches the error store passes through :func:`scrub_text` or
:func:`scrub_mapping` first. Pure Python and Django-optional: the literal
values of sensitive settings are masked when Django settings are available,
and skipped otherwise. Over-masking is preferred to leaking -- an error whose
message reads ``password=[Filtered]`` is still debuggable, while a stored
password is an incident.

What is masked:

* values of keys that look sensitive (password, secret, token, api key, auth,
  cookie, session, csrf, dsn, credential, signature, private key ...) in
  mappings, ``key=value`` text, JSON/dict reprs and HTTP header lines;
* value SHAPES that are secrets wherever they appear: URL userinfo
  (``scheme://user:pass@host``), bearer tokens, JWTs, provider key prefixes
  (``sk-``, ``ghp_``, ``github_pat_``, ``stx_``, ``xox?-``, ``AKIA``), PEM
  private keys;
* the literal value of every Django setting whose NAME looks sensitive
  (``SECRET_KEY``, ``*_PASSWORD``, ``*_TOKEN`` ...) and every database
  password, wherever that value appears;
* home-directory paths (``/home/<user>/``, ``/Users/<user>/``) -> ``~/``, so
  usernames do not land in the store.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from typing import Any

MASK = "[Filtered]"

_SENSITIVE_WORDS = (
    r"pass(?:word|wd|phrase)?|secret|token|api[_-]?key|apikey|auth|cookie|"
    r"session(?:id)?|csrf|dsn|credential|signature|private[_-]?key|bearer"
)
#: A mapping key or setting NAME that holds a secret.
SENSITIVE_KEY = re.compile(_SENSITIVE_WORDS, re.IGNORECASE)

_KEY_TOKEN = rf"[\w.-]*(?:{_SENSITIVE_WORDS})[\w.-]*"

_SHAPES: tuple[tuple[re.Pattern, str], ...] = (
    # PEM private keys (multi-line) first, before line-oriented rules.
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        MASK,
    ),
    # HTTP header lines carrying credentials.
    (
        re.compile(
            r"(?im)^(\s*(?:authorization|proxy-authorization|cookie|set-cookie|"
            r"x-api-key|x-auth-token|x-csrftoken)\s*:\s*).+$"
        ),
        r"\1" + MASK,
    ),
    # scheme://user:password@host -> scheme://[Filtered]@host
    (
        re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@:]+:[^\s/@]*@"),
        r"\1" + MASK + "@",
    ),
    (re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 " + MASK),
    # JWT
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"), MASK),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}"), MASK),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), MASK),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), MASK),
    (re.compile(r"\bstx_[A-Za-z0-9_-]{12,}"), MASK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), MASK),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MASK),
    # 'password': 'x'  /  "token": "x"   (dict repr, JSON)
    (
        re.compile(rf"""(?i)(['"]{_KEY_TOKEN}['"]\s*:\s*)(['"]).*?(?<!\\)\2"""),
        r"\1\2" + MASK + r"\2",
    ),
    # password=x  token=x  (query strings, kwargs reprs, env dumps)
    (
        re.compile(rf"""(?i)\b({_KEY_TOKEN})(\s*=\s*)(['"]?)[^\s'",;&)]+"""),
        r"\1\2\3" + MASK,
    ),
)

_HOME_PATH = re.compile(r"/(?:home|Users)/[^/\s'\":]+")

_settings_lock = threading.Lock()
_settings_literals: list[str] | None = None


def _collect_setting_literals() -> list[str]:
    """Literal values of sensitive Django settings (empty without Django)."""
    try:
        from django.conf import settings

        if not settings.configured:
            return []
        values: set[str] = set()
        for name in dir(settings):
            if not name.isupper() or not SENSITIVE_KEY.search(name):
                continue
            value = getattr(settings, name, None)
            if isinstance(value, str):
                values.add(value)
        for db in getattr(settings, "DATABASES", {}).values():
            if isinstance(db, Mapping) and isinstance(db.get("PASSWORD"), str):
                values.add(db["PASSWORD"])
        # Short values (and booleans-as-strings) would mask ordinary words.
        return sorted((v for v in values if len(v) >= 8), key=len, reverse=True)
    except Exception:
        return []


def setting_literals() -> list[str]:
    global _settings_literals
    with _settings_lock:
        if _settings_literals is None:
            _settings_literals = _collect_setting_literals()
        return _settings_literals


def reset_setting_literals() -> None:
    """Forget the cached literals (tests; settings overridden at runtime)."""
    global _settings_literals
    with _settings_lock:
        _settings_literals = None


def scrub_text(text: Any, limit: int | None = None) -> str:
    """Return ``text`` as a string with secrets and home paths masked."""
    if text is None:
        return ""
    out = text if isinstance(text, str) else str(text)
    for literal in setting_literals():
        if literal in out:
            out = out.replace(literal, MASK)
    for pattern, replacement in _SHAPES:
        out = pattern.sub(replacement, out)
    out = _HOME_PATH.sub("~", out)
    if limit is not None and len(out) > limit:
        out = out[:limit] + f"\n... [truncated {len(out) - limit} chars]"
    return out


def scrub_mapping(value: Any, depth: int = 0) -> Any:
    """Recursively scrub a JSON-like structure; sensitive keys lose their value."""
    if depth > 6:
        return MASK
    if isinstance(value, Mapping):
        out = {}
        for key, item in list(value.items())[:100]:
            skey = scrub_text(key, limit=200)
            if SENSITIVE_KEY.search(str(key)):
                out[skey] = MASK
            else:
                out[skey] = scrub_mapping(item, depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [scrub_mapping(item, depth + 1) for item in list(value)[:100]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return scrub_text(value, limit=2000)
