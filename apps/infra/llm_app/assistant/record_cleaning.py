"""Make a turn's data storable: secrets masked, images kept once.

A record is evidence that only staff may read, so masking must not be able to
hide what was written. The error store's rules (``errors_app.scrub``) prefer
masking too much and are not used here. A masked part

* has the exact shape of a secret: a key that parses, a token with a provider's
  prefix, a short ASCII value after ``password=``;
* leaves ``[masked 40 characters]`` where it stood, so its place and length
  stay visible;
* is one of at most :data:`MAX_MASKS` in a text: a text with more is not
  masked at all, because prose can be spelled as many small "secrets".
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
from collections.abc import Mapping
from typing import Any

from apps.infra.errors_app.scrub import SENSITIVE_KEY, setting_literals

#: ``author`` / ``authors`` contains "auth" but holds no secret.
_AUTHOR = re.compile(r"author(?!iz)", re.IGNORECASE)
#: Secrets one text may have masked.
MAX_MASKS = 3
#: Longest value after ``password=`` and longest provider token.
MAX_VALUE, MAX_TOKEN = 64, 200

_KEY_BLOCK = re.compile(
    r"-----BEGIN ([A-Z0-9 ]{0,30}PRIVATE KEY)-----\s*([A-Za-z0-9+/=\s]{1,20000}?)"
    r"\s*-----END \1-----"
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}")
_PREFIXED = re.compile(
    r"\b(?:(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}|(?:stx|scitex)_[A-Za-z0-9_-]{12,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}\b)"
)
_VALUE = re.compile(
    r"(?i)\b(?:pass(?:word|wd|phrase)?|secret|token|api[_-]?key|private[_-]?key"
    r"|bearer|dsn)(?:['\"]?\s*[=:]\s*['\"]?|\s+)([!-~]+)"
)
_URL_LOGIN = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/@:]+:([!-~]+?)@")
_DIGIT, _LETTER = re.compile(r"[0-9]"), re.compile(r"[A-Za-z]")


def mask(length: int) -> str:
    return f"[masked {length} characters]"


def _is_key(content: str) -> bool:
    """Whether a key block's content is a key: DER of its own length, or OpenSSH."""
    try:
        data = base64.b64decode("".join(content.split()), validate=True)
    except (binascii.Error, ValueError):
        return False
    if data.startswith(b"openssh-key-v1\x00"):
        return True
    if len(data) < 32 or data[0] != 0x30:
        return False
    if data[1] < 0x80:
        size, head = data[1], 2
    else:
        count = data[1] & 0x7F
        size, head = int.from_bytes(data[2 : 2 + count], "big"), 2 + count
    # SEQUENCE { INTEGER version, ... }, exactly as long as it says.
    return size + head == len(data) and data[head : head + 2] == b"\x02\x01"


def _is_jwt(text: str) -> bool:
    try:
        parts = [part + "=" * (-len(part) % 4) for part in text.split(".")[:2]]
        header, claims = (json.loads(base64.urlsafe_b64decode(p)) for p in parts)
    except (binascii.Error, ValueError):
        return False
    return isinstance(header, dict) and "alg" in header and isinstance(claims, dict)


def _looks_secret(value: str) -> bool:
    """Short, ASCII, and not a word: letters and digits together."""
    return 8 <= len(value) <= MAX_VALUE and bool(
        _DIGIT.search(value) and _LETTER.search(value)
    )


def _secrets(text: str) -> list[tuple[int, int]]:
    """Where *text* holds a secret, as ``(start, end)``, without overlaps."""
    found = []
    for literal in setting_literals():
        at = text.find(literal)
        while at >= 0:
            found.append((at, at + len(literal)))
            at = text.find(literal, at + len(literal))
    found += [m.span(2) for m in _KEY_BLOCK.finditer(text) if _is_key(m[2])]
    found += [m.span() for m in _JWT.finditer(text) if _is_jwt(m[0])]
    found += [
        m.span()
        for m in _PREFIXED.finditer(text)
        if len(m[0]) <= MAX_TOKEN and len(_DIGIT.findall(m[0])) >= 3
    ]
    for pattern in (_VALUE, _URL_LOGIN):
        for match in pattern.finditer(text):
            value = match[1].rstrip("'\",;)}]")
            if _looks_secret(value):
                found.append((match.start(1), match.start(1) + len(value)))
    spans: list[tuple[int, int]] = []
    for start, end in sorted(found, key=lambda span: (span[0], -span[1])):
        if not spans or start >= spans[-1][1]:
            spans.append((start, end))
    return spans


def masked_text(text: str) -> str:
    spans = _secrets(text)
    if len(spans) > MAX_MASKS:
        return text
    for start, end in reversed(spans):
        text = text[:start] + mask(end - start) + text[end:]
    return text


class RecordCleaner:
    """Cleans the parts of one turn; collects its images and what changed."""

    def __init__(self):
        #: SHA-256 of an attached image's data URL -> that URL, as sent.
        self.images: dict[str, str] = {}
        #: A stored text differs from the original (masked, or unstorable).
        self.masked = False

    def text(self, value: str) -> str:
        cleaned = masked_text(value)
        # PostgreSQL stores neither NUL nor lone surrogates.
        cleaned = cleaned.replace("\x00", "�")
        cleaned = cleaned.encode("utf-8", "replace").decode("utf-8")
        if cleaned != value:
            self.masked = True
        return cleaned

    def _image(self, url: str) -> str:
        digest = hashlib.sha256(url.encode("ascii")).hexdigest()
        self.images[digest] = url
        return f"[image sha256:{digest}]"

    def clean(self, value: Any, key: str = "") -> Any:
        """*value* as storable JSON, nothing cut."""
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, Mapping):
            return {
                self.text(str(name)): self.clean(item, str(name))
                for name, item in value.items()
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self.clean(item, key) for item in value]
        text = value if isinstance(value, str) else str(value)
        if key == "url" and text.startswith("data:image/"):
            if text.isascii() and "\x00" not in text:
                return self._image(text)
        if SENSITIVE_KEY.search(_AUTHOR.sub("", key)) and _looks_secret(text):
            if text.isascii() and not any(c.isspace() for c in text):
                self.masked = True
                return mask(len(text))
        return self.text(text)


# EOF
