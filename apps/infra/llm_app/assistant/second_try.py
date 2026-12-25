"""An answer of thinking only is asked for once more, unchanged.

A model of our own sometimes uses all its output tokens for thinking and writes no
word (``reply_end.LIMIT``, nothing visible). That is mostly chance. Counted on
2026-12-24 on qwen4-35b-a3b-fp8 with 208 hard questions, three runs each and 16384
output tokens: 8 of 624 runs ended so, and the 16 other runs of those questions were
right 13 times, wrong never, silent twice and cut off once.

* Once per turn, and only while the turn has at least the time left that the first
  try took. The person reads that it is tried again.
* Only for a model of our own: with a paid one it would cost the person twice, and
  nobody has counted there.
* Without a ``temperature``, as in that count: the server's own choice. A low one
  makes a model repeat itself.
* A limit for the thinking is no way out: it turns silence into wrong answers
  (``thinking_tokens`` in destinations.py).
"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing

from django.utils import translation
from django.utils.translation import gettext as _

from .reply_end import CUT_OFF, LIMIT

logger = logging.getLogger(__name__)


def again_event(language: str | None = None) -> dict:
    """The line that stands in the pane until the second answer comes."""
    with translation.override(language or translation.get_language()):
        text = _("The AI did not get to an answer. It is trying once more…")
    return {"type": "waiting", "text": text}


def _only_thought(message: dict) -> bool:
    """Whether a round's *message* ended at its limit with nothing to use."""
    cut = message.get("cut_off") or {}
    return (
        cut.get("why") == LIMIT
        and not (message.get("content") or "").strip()
        and not message.get("tool_calls")
    )


async def _with_notice(events, language) -> AsyncIterator:
    """*events* of the second try behind the notice. The pane takes it away at the
    next event, so it is said again after the count of tokens that comes first."""
    notice = again_event(language)
    yield notice
    first = True
    async for event in events:
        yield event
        first = first and isinstance(event, dict) and event["type"] == "context_usage"
        if first:
            yield notice


class SecondTry:
    """The one second try of a turn. *left* says how many seconds the turn really has:
    not the time a last round is given in any case (``CLOSING_SECONDS``)."""

    def __init__(self, entry, left: Callable[[], float], language: str | None = None):
        self._entry, self._left, self._language = entry, left, language
        self._used = False

    def _granted(self, started: float) -> bool:
        took = time.monotonic() - started
        if self._used or not self._entry.self_hosted or self._left() < took:
            return False
        self._used = True
        return True

    def _log(self, answered: bool) -> None:
        """Counted without content, to compare with the numbers above. A warning, as
        the cut-off answer before it: the site keeps no quieter lines of apps."""
        logger.warning(
            "second try after thinking only: model=%s answered=%s",
            self._entry.model,
            "yes" if answered else "no",
        )

    async def round(self, ask: Callable[..., AsyncIterator]) -> AsyncIterator:
        """The events of ``ask()``, one round that ends with ``("message", …)``."""
        started = time.monotonic()
        async with aclosing(ask()) as events:
            async for event in events:
                if not isinstance(event, tuple):
                    yield event
                    continue
                if not (_only_thought(event[1]) and self._granted(started)):
                    yield event
                    return
        async with aclosing(ask(temperature=None)) as events:
            async for event in _with_notice(events, self._language):
                if isinstance(event, tuple):
                    self._log(not _only_thought(event[1]))
                yield event

    async def stream(self, ask: Callable[..., AsyncIterator]) -> AsyncIterator[dict]:
        """The events of ``ask()``, an answer streamed as it is written."""
        started = time.monotonic()
        async with aclosing(ask()) as events:
            async for event in events:
                silent = event["type"] == CUT_OFF and not event["visible"]
                if silent and event["why"] == LIMIT and self._granted(started):
                    break
                yield event
            else:
                return
        answered = False
        async with aclosing(ask(temperature=None)) as events:
            async for event in _with_notice(events, self._language):
                answered = answered or event["type"] == "chunk"
                yield event
        self._log(answered)


# EOF
