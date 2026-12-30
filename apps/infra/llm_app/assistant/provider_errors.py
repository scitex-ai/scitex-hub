"""What an AI provider's refusal means for the pane.

Split out of transport.py (size), which re-exports what others use. The
provider's own words are read here and logged there, never shown.
"""

from __future__ import annotations

import re


class TransportError(Exception):
    """The destination failed; the message is safe to show.

    ``category`` is what the pane tells the user: ``rate_limited`` (the
    provider's per-minute limit), ``too_large`` (one request over it),
    ``timeout``, ``unavailable`` (5xx / network) or ``provider``.
    """

    def __init__(
        self,
        message: str = "The configured AI endpoint failed.",
        *,
        category: str = "provider",
        status: int | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.category = category
        self.status = status
        self.retry_after = retry_after


class ProviderError(Exception):
    """An HTTP error answer of the provider: status, its error object, headers."""

    def __init__(self, status: int, error: dict, headers):
        super().__init__(f"provider answered {status}")
        self.status = status
        self.error = error
        self.headers = headers

    def as_transport_error(self) -> TransportError:
        code = str(self.error.get("code") or self.error.get("type") or "")
        if self.status == 413 or "too large" in self.message().lower():
            category = "too_large"
        elif self.status == 429 or "rate_limit" in code:
            category = "rate_limited"
        elif self.status >= 500:
            category = "unavailable"
        else:
            category = "provider"
        return TransportError(
            category=category,
            status=self.status,
            retry_after=retry_after_of(self),
        )

    def message(self) -> str:
        return str(self.error.get("message") or "")

    def is_malformed_tool_call(self) -> bool:
        """The model answered, but with a tool call the provider cannot parse."""
        return self.status == 400 and self.error.get("code") == "tool_use_failed"

    def asks_for_too_much(self) -> bool:
        """The reply asked for is too large; the request itself may fit."""
        return self.status == 400 and bool(_TOO_MUCH_OUTPUT.search(self.message()))

    def is_beyond_context(self) -> bool:
        """The request alone is longer than the model can read."""
        return self.status == 400 and (
            self.error.get("code") == "context_length_exceeded"
            or bool(_TOO_LONG.search(self.message()))
        )


ORG = re.compile(r"organization `[^`]*`")
LIMITS = re.compile(r"Limit (\d+), Used (\d+), Requested (\d+)")
#: vLLM: "max_tokens=200000 cannot be greater than max_model_len=131072"; older
#: ones: "'max_tokens' ... is too large", "(... in the messages, ... in the completion)".
_TOO_MUCH_OUTPUT = re.compile(
    r"max_tokens.{0,60}(?:too large|cannot be greater)|in the completion", re.I | re.S
)
#: vLLM: "... your prompt contains 131526 input tokens, which exceeds this limit".
_TOO_LONG = re.compile(r"context length|reduce the length of the", re.I)
_TRY_AGAIN = re.compile(r"try again in (?:(\d+)m)?([\d.]+)s")


def retry_after_of(exc: ProviderError) -> float | None:
    header = (exc.headers.get("retry-after") if exc.headers else None) or ""
    try:
        return max(0.0, float(header))
    except ValueError:
        pass
    found = _TRY_AGAIN.search(exc.message())
    if found:
        return int(found.group(1) or 0) * 60 + float(found.group(2))
    return None


# EOF
