"""How long one reply of a destination may be: the one place that decides it.

Measured on 2026-12-23 with 30 people at once on our own Qwen model: with 2048
output tokens, 29 of 130 short office questions were cut off, and 6 of them
showed nothing at all, because the model's thinking counts as output too.

* A destination of our own (``"self_hosted": true``; nobody pays per token) gets
  ``SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS`` (default 16384): half the room the history budget
  leaves free in the context (``SCITEX_HUB_ASSISTANT_CONTEXT_RESERVE_TOKENS``,
  32768). Measured on 2026-12-24 with 30 people at once on 208 hard questions, three
  rounds: 597 of 624 answers right instead of 560 with 8192, none of the longer ones
  turned wrong, and the slowest was complete after 226 of a turn's 600 seconds.
* Every other destination keeps its small limits: 1000 for a round that may call
  tools, 2048 for a plain streamed answer.
* An entry's own ``"reply_tokens"`` wins over both.

The request and the reply share the model's context. A server that finds the
limit itself too large is asked once more with the small one (``transport.py``);
one that has less room left (vLLM) answers all the same and stops there, which
``reply_end.why_cut`` tells apart.
"""

from __future__ import annotations

from django.conf import settings

#: A round that may call tools. Groq counts it in the per-minute limit before
#: anything is generated, and pane answers are short.
DEFAULT_MAX_REPLY_TOKENS = 1000
#: A plain streamed answer (a destination without tools).
DEFAULT_STREAMED_REPLY_TOKENS = 2048
#: A reply of a model of our own, its thinking included.
DEFAULT_SELF_HOSTED_REPLY_TOKENS = 16384

#: Seconds a provider may stay silent. For an answer that is not streamed that is
#: all the time it is written in.
SILENCE_SECONDS = 60
#: The same for a model of our own, whose answers are always streamed: before the
#: first word many long requests may stand in its queue. The turn's own time
#: (``SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS``) ends an answer that takes longer.
SELF_HOSTED_SILENCE_SECONDS = 300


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


def silence_seconds(entry) -> float:
    """How long *entry* may stay silent before it counts as gone."""
    return SELF_HOSTED_SILENCE_SECONDS if entry.self_hosted else SILENCE_SECONDS


# EOF
