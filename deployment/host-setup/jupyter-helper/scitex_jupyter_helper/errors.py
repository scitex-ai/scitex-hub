"""The one error type a verb raises; ``code`` is what the caller sees."""

from __future__ import annotations


class HelperError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail
