"""Make a turn's data storable: secrets masked, images kept once.

Uses the masking rules of ``errors_app.scrub`` (:func:`scrub_text`), text by
text. Its ``scrub_mapping`` is not used: it also cuts long texts, long lists
and deep structures, and a turn record must be complete.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from typing import Any

from apps.infra.errors_app.scrub import MASK, SENSITIVE_KEY, scrub_text

#: ``author`` / ``authors`` contains "auth" but holds no secret.
_AUTHOR = re.compile(r"author(?!iz)", re.IGNORECASE)


class RecordCleaner:
    """Cleans the parts of one turn; collects its images and what changed."""

    def __init__(self):
        #: SHA-256 of an attached image's data URL -> that URL, as sent.
        self.images: dict[str, str] = {}
        #: A stored text differs from the original (masked, or unstorable).
        self.masked = False

    def text(self, value: str) -> str:
        cleaned = scrub_text(value)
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
        if text and SENSITIVE_KEY.search(_AUTHOR.sub("", key)):
            self.masked = True
            return MASK
        return self.text(text)


# EOF
