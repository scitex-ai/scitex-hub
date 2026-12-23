"""How long one reply of a destination may be: the one place that decides it.

Measured on 2026-12-23 with 30 people at once on our own Qwen model: with 2048
output tokens, 29 of 130 short office questions were cut off, and 6 of them
showed nothing at all, because the model's thinking counts as output too.

* A destination of our own (``"self_hosted": true``; nobody pays per token) gets
  ``SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS`` (default 8192): four times
  the limit that cut 22 % of the answers, a quarter of the room the history
  budget leaves free in the context (``SCITEX_HUB_ASSISTANT_CONTEXT_RESERVE_
  TOKENS``, 32768), and an answer that uses all of it still ends within the
  turn's 600 seconds.
* Every other destination keeps its small limits: 1000 for a round that may call
  tools, 2048 for a plain streamed answer.
* An entry's own ``"reply_tokens"`` wins over both.

The request and the reply share the model's context. A larger limit is therefore
made smaller when a long conversation leaves less room (:func:`fitted`), and a
server that still finds the request too long is asked once more with the small
limit (``transport.py``): no request fails that the small limit would have let
through.
"""

from __future__ import annotations

import json

from django.conf import settings

#: A round that may call tools. Groq counts it in the per-minute limit before
#: anything is generated, and pane answers are short.
DEFAULT_MAX_REPLY_TOKENS = 1000
#: A plain streamed answer (a destination without tools).
DEFAULT_STREAMED_REPLY_TOKENS = 2048
#: A reply of a model of our own, its thinking included.
DEFAULT_SELF_HOSTED_REPLY_TOKENS = 8192

#: Seconds a provider may take before it answers.
ANSWER_SECONDS = 60
#: The slowest one answer is expected to be written on a model of our own. A
#: reply that is not streamed comes only when all of it is written.
TOKENS_PER_SECOND = 30

#: The estimate of a request is raised by this: tokenizers differ.
MARGIN = 1.25


def _positive(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def reply_budget() -> int:
    """``SCITEX_HUB_ASSISTANT_MAX_REPLY_TOKENS`` (default 1000)."""
    return _positive("SCITEX_HUB_ASSISTANT_MAX_REPLY_TOKENS", DEFAULT_MAX_REPLY_TOKENS)


def small_limit(*, streamed: bool = False) -> int:
    """The limit of a destination that says nothing about itself."""
    return DEFAULT_STREAMED_REPLY_TOKENS if streamed else reply_budget()


def reply_limit(entry, *, streamed: bool = False) -> int:
    """The most tokens one reply of *entry* may have, its thinking included."""
    if entry.reply_tokens > 0:
        return entry.reply_tokens
    if entry.self_hosted:
        return _positive(
            "SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS",
            DEFAULT_SELF_HOSTED_REPLY_TOKENS,
        )
    return small_limit(streamed=streamed)


def request_tokens(messages: list[dict], tools: list[dict] | None) -> int:
    """The estimated tokens of a request, on the high side."""
    from .context_usage import _message_tokens, _tokens

    size = sum(_message_tokens(message)[0] for message in messages)
    if tools:
        size += _tokens(json.dumps(tools, ensure_ascii=False))
    return int(size * MARGIN)


def fitted(entry, limit: int, smallest: int, messages, tools=None) -> int:
    """*limit*, or what the context has left beside the request; never less than
    *smallest*. A limit that is not above *smallest* stays as it is."""
    if limit <= smallest or entry.context_tokens <= 0:
        return limit
    room = entry.context_tokens - request_tokens(messages, tools)
    return max(smallest, min(limit, room))


def answer_seconds(entry, limit: int) -> float:
    """How long a reply that is not streamed may take."""
    if not entry.self_hosted:
        return ANSWER_SECONDS
    return ANSWER_SECONDS + limit / TOKENS_PER_SECOND


# EOF
